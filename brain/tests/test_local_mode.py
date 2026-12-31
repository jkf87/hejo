"""로컬 모드: OpenAI(Codex)로 아무것도 보내지 않는다.

- 단위: HEJO_MODE=local 이면 codex 클라이언트를 만들지 않는다.
- 끝까지: 브레인을 따로 띄우고(가짜 OpenAI 호환 서버 + 가짜 맥), 작업 하나를 돌리는 동안
  브레인 프로세스의 TCP 연결을 lsof 로 훑어 127.0.0.1 밖이 0개인지, codex 가 한 번도 실행되지 않았는지 본다.
- 앱은 로컬인데 브레인이 ChatGPT(app-server)로 켜져 있으면 작업을 거절하고 codex 를 띄우지 않는다.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hejo import codex_client as cc
from hejo.planner import SCHEMA, SYSTEM

from fakemac import FakeMac
from test_w6_openai import _Srv

SRC = Path(os.environ.get("OSD_TEST_SRC", Path(__file__).resolve().parents[1] / "src"))
# 묶음 안 파이썬으로 브레인을 띄워 볼 때: OSD_TEST_PYTHON=<앱>/Contents/Resources/python/bin/python3 OSD_TEST_SRC=<앱>/Contents/Resources/brain
BRAIN_PY = os.environ.get("OSD_TEST_PYTHON", sys.executable)


def test_local_mode_refuses_codex_clients(monkeypatch):
    monkeypatch.setenv("HEJO_MODE", "local")
    for backend in ("app-server", "exec", None):
        with pytest.raises(cc.CodexError):
            cc.make_client(SYSTEM, SCHEMA, backend=backend)
    with pytest.raises(cc.CodexError):
        cc.AppServerClient(SYSTEM, SCHEMA)
    with pytest.raises(cc.CodexError):
        cc.ExecClient(SYSTEM, SCHEMA)
    assert isinstance(cc.make_client(SYSTEM, SCHEMA, backend="openai", base_url="http://127.0.0.1:9/v1"), cc.OpenAIClient)


def test_chatgpt_mode_unchanged(monkeypatch):
    monkeypatch.delenv("HEJO_MODE", raising=False)
    assert not cc.local_mode()


def _fake_codex(tmp: Path) -> tuple[Path, Path]:
    """실행되면 표시 파일을 남기는 가짜 codex."""
    mark = tmp / "codex_ran"
    exe = tmp / "codex"
    exe.write_text(f"#!/bin/sh\necho ran >> '{mark}'\nsleep 30\n")
    exe.chmod(0o755)
    return exe, mark


def _outside_conns(pid: int) -> list[str]:
    """그 프로세스(와 자식)의 인터넷 소켓 중 주소가 127.0.0.1·::1·* 가 아닌 것."""
    pids = [str(pid)] + subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    bad = []
    for p in pids:
        bad += parse_lsof(subprocess.run(["lsof", "-nP", "-a", "-i", "-p", p], capture_output=True, text=True).stdout)
    return bad


def parse_lsof(out: str) -> list[str]:
    bad = []
    for line in out.splitlines()[1:]:
        name = next((t for t in reversed(line.split()) if ":" in t), "")
        for side in name.split("->"):
            host = side.rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "[::1]", "*", "localhost"):
                bad.append(line)
                break
    return bad


def test_parse_lsof_catches_outside():
    head = "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
    ok = head + "python 1 u 5u IPv4 0x1 0t0 TCP 127.0.0.1:50000->127.0.0.1:8080 (ESTABLISHED)\n"
    out = head + "python 1 u 6u IPv4 0x2 0t0 TCP 192.0.2.3:50001->203.0.113.1:443 (ESTABLISHED)\n"
    assert parse_lsof(ok) == [] and len(parse_lsof(out)) == 1


async def _run(env: dict, sock: Path, app_mode: str | None, text: str, conns: list, pid_box: list) -> dict:
    proc = subprocess.Popen([BRAIN_PY, "-s", "-m", "hejo.cli", "serve", "--no-voice"] + env.pop("_ARGS"),
                            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    pid_box.append(proc.pid)
    try:
        for _ in range(100):
            if sock.exists():
                break
            await asyncio.sleep(0.05)
        mac = FakeMac(sock)
        await mac.connect()
        if app_mode:
            await mac.send({"type": "mode", "mode": app_mode})
        r, w = await asyncio.open_unix_connection(str(sock))
        w.write((json.dumps({"type": "hello", "role": "control", "v": 1}) + "\n").encode())
        w.write((json.dumps({"type": "task", "text": text}) + "\n").encode())
        await w.drain()
        deadline = time.time() + 30
        while time.time() < deadline:
            conns.extend(_outside_conns(proc.pid))
            try:
                line = await asyncio.wait_for(r.readline(), 0.3)
            except asyncio.TimeoutError:
                continue
            if not line:
                break
            m = json.loads(line)
            if m.get("type") == "finish":
                conns.extend(_outside_conns(proc.pid))
                w.close()
                await mac.close()
                return m
        raise AssertionError("finish 가 오지 않음")
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _env(tmp: Path, codex: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEJO_")}
    env.update({"PYTHONPATH": str(SRC), "HEJO_SOCK": str(tmp / "a.sock"), "HEJO_RUNS": str(tmp / "runs"),
                "HEJO_CODEX": str(codex), "PATH": f"{codex.parent}:/usr/bin:/bin:/usr/sbin:/sbin",
                "HEJO_BRAIN_JSON": str(tmp / "brain.json")})
    return env


STOP = json.dumps({"note": "n", "memo": "m", "items": [
    {"op": "stop", "label": "", "keys": None, "text": None, "key": None, "x": None, "y": None,
     "button": None, "count": None, "dir": None, "px": None, "ok": False, "answer": "모르겠어요"}]})


@pytest.mark.skipif(shutil.which("lsof") is None, reason="lsof 없음")
def test_local_mode_end_to_end_no_outside_no_codex(isolated):
    tmp = isolated
    codex, mark = _fake_codex(tmp)
    srv = _Srv([STOP] * 10)
    try:
        env = _env(tmp, codex)
        env.update({"HEJO_MODE": "local", "HEJO_BASE_URL": srv.url, "_ARGS": ["--backend", "openai"]})
        conns, pid = [], []
        fin = asyncio.run(_run(env, tmp / "a.sock", "local", "계산기 열어 줘", conns, pid))
    finally:
        srv.close()
    assert srv.bodies, "가짜 로컬 서버에 묻지 않음"
    assert fin["ok"] is False and "모르" in (fin.get("answer") or ""), fin
    assert conns == [], f"바깥 연결: {conns}"
    assert not mark.exists(), "로컬 모드에서 codex 가 실행됨"


def test_app_local_but_brain_chatgpt_refuses(isolated):
    tmp = isolated
    codex, mark = _fake_codex(tmp)
    env = _env(tmp, codex)
    env.update({"_ARGS": ["--backend", "app-server"]})
    conns, pid = [], []
    fin = asyncio.run(_run(env, tmp / "a.sock", "local", "계산기 열어 줘", conns, pid))
    assert fin["ok"] is False and fin["error"] == "local mode mismatch", fin
    assert not mark.exists(), "앱이 로컬인데 codex 가 실행됨"
