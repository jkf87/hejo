"""control 쪽 클라이언트(명령줄·MCP·측정이 쓴다)."""
from __future__ import annotations

import json
import socket
import time

from .protocol import decode, encode, sock_path, runs_dir, tcp_port, read_conn, conn_path


class ControlError(RuntimeError):
    pass


def _connect(timeout: float = 3.0) -> socket.socket:
    hello = {"type": "hello", "role": "control", "v": 1}
    if tcp_port() is not None:
        # 윈도우: 127.0.0.1 TCP. 자리와 이번 실행의 토큰은 brain.json 에서 읽는다.
        try:
            c = read_conn()
            s = socket.create_connection(("127.0.0.1", int(c["port"])), timeout=timeout)
        except (OSError, ValueError, KeyError) as e:
            raise ControlError(f"brain not running ({conn_path()}): {e}") from e
        s.settimeout(timeout)
        hello["token"] = c.get("token", "")
    else:
        p = sock_path()
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(str(p))
        except OSError as e:
            s.close()
            raise ControlError(f"brain not running ({p}): {e}") from e
    s.sendall(encode(hello))
    return s


def run(text: str | None = None, audio_path: str | None = None, timeout: float = 700.0,
        on_status=None, send_only_to: str | None = None) -> dict:
    """지시 하나를 보내고 finish 를 기다린다. finish 메시지(+task_id·text)를 돌려준다.

    send_only_to: 이 작업에서만, 메신저 창 제목이 글자까지 같으면 묻지 않고 보낸다(명령줄 run 만 쓴다. MCP 는 내지 않는다)."""
    s = _connect()
    msg = {"type": "task", "audio_path": audio_path} if audio_path else {"type": "task", "text": text}
    if send_only_to:
        msg["send_only_to"] = send_only_to
    s.sendall(encode(msg))
    s.settimeout(1.0)
    buf, task_id, accepted_text, steered = b"", None, None, False
    end = time.monotonic() + timeout
    try:
        while time.monotonic() < end:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise ControlError("brain closed the connection")
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                m = decode(line)
                if not m:
                    continue
                if m["type"] == "accepted" and task_id is None:
                    task_id, accepted_text = m.get("task_id"), m.get("text")
                elif m["type"] == "status" and on_status:
                    on_status(m)
                elif m["type"] == "accepted" and m.get("steers") and steered:
                    task_id, steered = m.get("task_id"), False   # 바로잡은 말로 이어 받은 작업을 따라간다
                elif m["type"] == "finish" and m.get("error") == "steered" and m.get("task_id") == task_id:
                    steered = True   # 끝난 것이 아니다: 이어 받는 작업의 finish 를 기다린다
                elif m["type"] == "finish" and not steered and (task_id is None or m.get("task_id") in (task_id, None)):
                    m.setdefault("text", accepted_text)
                    if task_id and not m.get("task_id"):
                        m["task_id"] = task_id
                    m["text"] = accepted_text
                    return m
        raise ControlError("timeout waiting for finish")
    finally:
        s.close()


def stop() -> dict:
    s = _connect()
    s.sendall(encode({"type": "stop"}))
    s.close()
    return {"ok": True, "sent": "stop"}


def status() -> dict:
    """소켓이 살아 있는지 + 마지막 실행 요약. 규격 밖 메시지를 쓰지 않는다."""
    out: dict = {"socket": str(conn_path() if tcp_port() is not None else sock_path()), "running": False, "last_run": None}
    try:
        _connect(1.0).close()
        out["running"] = True
    except ControlError as e:
        out["error"] = str(e)
    rd = runs_dir()
    if rd.exists():
        runs = sorted((p for p in rd.iterdir() if p.is_dir()), key=lambda p: p.name)
        for p in reversed(runs):
            f = p / "summary.json"
            if f.exists():
                try:
                    out["last_run"] = json.loads(f.read_text())
                except json.JSONDecodeError:
                    pass
                break
        if runs and not (runs[-1] / "summary.json").exists():
            out["in_progress"] = runs[-1].name
    return out


def steer(text: str | None = None, audio_path: str | None = None) -> dict:
    """하던 일에 말을 얹는다(도중에 바로잡기). 글 또는 녹음 파일. 답은 브레인이 받았는지다."""
    s = _connect()
    try:
        s.sendall(encode({"type": "steer", "audio_path": audio_path} if audio_path and not text
                         else {"type": "steer", "text": text}))
        s.settimeout(5.0)
        buf = b""
        while True:
            c = s.recv(65536)
            if not c:
                raise ControlError("brain closed the connection")
            buf += c
            *lines, buf = buf.split(b"\n")
            for l in lines:
                m = decode(l)
                if m and m.get("type") == "steered":
                    return {"ok": bool(m.get("ok")), "sent": "steer"}
    except OSError as e:
        raise ControlError(f"no answer: {e}") from e
    finally:
        s.close()
