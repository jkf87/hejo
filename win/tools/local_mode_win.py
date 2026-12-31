"""윈도우 묶음 시험: 로컬 모드 브레인이 OpenAI(Codex)로 아무것도 보내지 않는지 본다(규격 3절, brain/tests/test_local_mode.py 의 윈도우판).

    <설치>\\python\\python.exe -s win\\tools\\local_mode_win.py <설치 폴더> <저장소 brain\\tests 폴더> <임시 폴더>

- 가짜 OpenAI 호환 서버(127.0.0.1)와 가짜 앱(127.0.0.1 TCP + brain.json 토큰)을 띄운다. 실제 화면은 건드리지 않는다.
- 묶음 파이썬으로 브레인을 앱과 같은 환경(사용자 환경을 물려받지 않음)으로 켜고 과제 하나를 돌린다.
- 도는 동안 브레인과 그 자식의 TCP 연결을 netstat 로 훑어 127.0.0.1 밖이 0개인지, 가짜 codex 가 한 번도 실행되지 않았는지 본다.
- 앱은 로컬인데 브레인이 ChatGPT(app-server)로 켜져 있으면 작업을 거절하는지도 본다.
결과는 JSON 한 줄. 모두 맞으면 종료 코드 0.
"""
from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

INST, TESTS, TMP = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path[:0] = [str(INST / "brain"), str(TESTS)]

from fakemac import FakeMac  # noqa: E402
from hejo.protocol import encode  # noqa: E402

STOP = json.dumps({"note": "n", "memo": "m", "items": [
    {"op": "stop", "label": "", "keys": None, "text": None, "key": None, "x": None, "y": None,
     "button": None, "count": None, "dir": None, "px": None, "ok": False, "answer": "모르겠어요"}]})


class _Srv:
    """가짜 OpenAI 호환 서버(127.0.0.1). brain/tests/test_w6_openai.py 의 것과 같다(묶음에는 pytest 가 없어 옮겨 둠)."""

    def __init__(self, replies):
        self.replies, self.bodies = list(replies), []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers["Content-Length"])
                outer.bodies.append(len(self.rfile.read(n)))
                text = outer.replies.pop(0) if outer.replies else "{}"
                out = json.dumps({"choices": [{"message": {"content": text}}],
                                  "usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"

    def close(self):
        self.httpd.shutdown()


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def tree(pid: int) -> set[int]:
    """pid 와 그 자손(Toolhelp 스냅숏)."""
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = k.CreateToolhelp32Snapshot(2, 0)
    e = PROCESSENTRY32W(); e.dwSize = ctypes.sizeof(e)
    kids: dict[int, list[int]] = {}
    ok = k.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        kids.setdefault(e.th32ParentProcessID, []).append(e.th32ProcessID)
        ok = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    out, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p in out:
            continue
        out.add(p)
        todo += kids.get(p, [])
    return out


def outside(pid: int) -> list[str]:
    """그 프로세스 묶음의 TCP 연결 중 주소가 127.0.0.1·::1·0.0.0.0 이 아닌 것."""
    pids = tree(pid)
    bad = []
    out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, errors="replace").stdout
    for line in out.splitlines():
        t = line.split()
        if len(t) < 4 or t[0] not in ("TCP", "UDP") or not t[-1].isdigit() or int(t[-1]) not in pids:
            continue
        for addr in (t[1], t[2]):
            host = addr.rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "[::1]", "0.0.0.0", "[::]", "*"):
                bad.append(" ".join(t))
                break
    return bad


class FakeWinApp(FakeMac):
    """가짜 윈도우 앱: brain.json 의 자리·토큰으로 TCP 에 붙는다."""

    def __init__(self, conn_file: Path, **kw):
        super().__init__(conn_file, **kw)
        self.conn_file = conn_file

    async def connect(self):
        c = json.loads(self.conn_file.read_text(encoding="utf-8"))
        self.r, self.w = await asyncio.open_connection("127.0.0.1", int(c["port"]), limit=64 * 1024 * 1024)
        await self.send({"type": "hello", "role": "mac", "v": 1, "os": "windows", "token": c["token"]})
        await self.send({"type": "screen", "w": 1512, "h": 945, "scale": 1})
        self.loop_task = asyncio.create_task(self._loop())


def brain_env(d: Path, codex: Path, mode: str, base_url: str | None) -> dict:
    """앱(BrainProc.MakePlan)과 같은 꼴: 정한 것만 넘긴다."""
    sr = os.environ.get("SystemRoot", r"C:\Windows")
    env = {"SystemRoot": sr, "PATH": f"{codex.parent};{sr}\\System32;{sr}", "TEMP": str(d), "TMP": str(d),
           "LOCALAPPDATA": str(d), "USERPROFILE": str(d), "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONPATH": str(INST / "brain"),
           "HEJO_CONN": str(d / "brain.json"), "HEJO_RUNS": str(d / "runs"),
           "HEJO_CODEX": str(codex), "HEJO_MODE": mode, "OSD_VOICE_DIR": str(INST / "voice")}
    if base_url:
        env["HEJO_BASE_URL"] = base_url
    return env


async def run_task(env: dict, backend: str, d: Path, app_mode: str) -> tuple[dict, list[str], int]:
    conn = d / "brain.json"
    if conn.exists():
        conn.unlink()
    log = open(d / f"brain-{backend}.log", "ab")
    proc = subprocess.Popen([str(INST / "python" / "python.exe"), "-s", "-m", "hejo.cli", "serve", "--backend", backend, "--no-voice"],
                            env=env, cwd=str(INST), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                            creationflags=0x00000200 | 0x08000000)
    conns: list[str] = []
    try:
        for _ in range(200):
            if conn.exists():
                break
            await asyncio.sleep(0.05)
        app = FakeWinApp(conn)
        await app.connect()
        await app.send({"type": "mode", "mode": app_mode})
        c = json.loads(conn.read_text(encoding="utf-8"))
        r, w = await asyncio.open_connection("127.0.0.1", int(c["port"]))
        w.write(encode({"type": "hello", "role": "control", "v": 1, "token": c["token"]}))
        w.write(encode({"type": "task", "text": "계산기 열어 줘"}))
        await w.drain()
        deadline = time.time() + 40
        while time.time() < deadline:
            conns += outside(proc.pid)
            try:
                line = await asyncio.wait_for(r.readline(), 0.3)
            except asyncio.TimeoutError:
                continue
            if not line:
                break
            m = json.loads(line)
            if m.get("type") == "finish":
                conns += outside(proc.pid)
                w.close()
                await app.close()
                return m, conns, proc.pid
        raise AssertionError("finish 가 오지 않음")
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    mark = TMP / "codex_ran.txt"
    codex = TMP / "codex.cmd"
    codex.write_text(f'@echo ran>>"{mark}"\r\n@ping -n 30 127.0.0.1 >nul\r\n', encoding="ascii")
    res: dict = {}
    srv = _Srv([STOP] * 10)
    try:
        d = TMP / "local"; d.mkdir(exist_ok=True)
        fin, conns, _ = asyncio.run(run_task(brain_env(d, codex, "local", srv.url), "openai", d, "local"))
    finally:
        srv.close()
    res["local_asked_fake_server"] = len(srv.bodies)
    res["local_finish"] = {k: fin.get(k) for k in ("ok", "answer", "error")}
    res["local_outside_conns"] = conns
    res["local_codex_ran"] = mark.exists()
    d2 = TMP / "mismatch"; d2.mkdir(exist_ok=True)
    fin2, conns2, _ = asyncio.run(run_task(brain_env(d2, codex, "chatgpt", None), "app-server", d2, "local"))
    res["mismatch_finish"] = {k: fin2.get(k) for k in ("ok", "error")}
    res["mismatch_codex_ran"] = mark.exists()
    ok = (res["local_asked_fake_server"] > 0 and fin.get("ok") is False and "모르" in (fin.get("answer") or "")
          and conns == [] and not res["local_codex_ran"]
          and fin2.get("error") == "local mode mismatch" and not res["mismatch_codex_ran"])
    res["pass"] = ok
    print(json.dumps(res, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
