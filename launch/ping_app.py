"""브레인을 거쳐 맥 앱이 답하는지 본다(동작 없음). 비교 실행기가 과제 사이에 쓴다.

답이 없거나, 작업이 없는데 실행 줄이 돌고 있거나, 확인 창이 떠 있으면 1 을 낸다.
소켓: HEJO_SOCK 또는 ~/Library/Application Support/hejo/agent.sock
"""
import json, pathlib, socket, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "brain/src"))
from hejo.protocol import sock_path

path = str(sock_path())
try:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    s.connect(path)
    s.sendall(b'{"type":"hello","role":"control","v":1}\n{"type":"ping"}\n')
    buf = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            raise ConnectionError("brain closed")
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            m = json.loads(line or b"{}")
            if m.get("type") == "pong":
                why = (m.get("error") if not m.get("ok") else
                       "app busy with no task" if m.get("busy") and not m.get("task") else
                       "confirm window open" if m.get("confirm") else "")
                print("pong ok" if not why else f"pong bad: {why}")
                sys.exit(1 if why else 0)
except (OSError, ValueError) as e:
    print(f"pong bad: {e}")
    sys.exit(1)
