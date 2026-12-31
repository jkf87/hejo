"""FIX_W2_3: 맥 앱이 붙은 채로 SIGINT·SIGTERM 에 2초 안에 꺼지고, 소켓을 지우고, 자식을 남기지 않는다."""
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

FAKEVOICE = str(Path(__file__).parent / "fakevoice")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # 좀비는 죽은 것으로 본다
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_serve_exits_fast_with_mac_attached(isolated, sig):
    d = isolated
    env = dict(os.environ, OSD_VOICE_DIR=FAKEVOICE, OSD_FAKE_CHILD_PID=str(d / "child.pid"))
    p = subprocess.Popen([sys.executable, "-m", "hejo.cli", "serve"], env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    sock = Path(env["HEJO_SOCK"])
    for _ in range(100):
        if sock.exists() and (d / "child.pid").exists():
            break
        time.sleep(0.05)
    child = int((d / "child.pid").read_text())
    assert _alive(child)
    conns = []
    for role in ("mac", "control"):
        s = socket.socket(socket.AF_UNIX)
        s.connect(str(sock))
        s.sendall(('{"type":"hello","role":"%s","v":1}\n' % role).encode())
        conns.append(s)
    time.sleep(0.3)
    t0 = time.monotonic()
    p.send_signal(sig)
    try:
        p.wait(2.0)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait()
        pytest.fail("serve did not exit within 2s")
    dt = time.monotonic() - t0
    for s in conns:
        s.close()
    assert dt < 2.0
    assert not sock.exists()
    time.sleep(0.2)
    assert not _alive(child)
    left = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.strip()
    assert left == ""
