"""윈도우 묶음(또는 설치된 폴더)에서 개인 정보를 훑는다. 맥 mac/scripts/scan-private.py 를 그대로 쓰고, 찾을 말에 윈도우 값을 더한다.
    python.exe -s -I scan_private_win.py <폴더> [--extra <말 목록 파일>]
더하는 말: 윈도우 계정 이름, 홈 경로(\\ 와 / 둘 다, UTF-8·UTF-16), 컴퓨터 이름, ipconfig 의 IPv4.
--extra 파일(한 줄에 하나, 저장소에 넣지 않음)로 맥 쪽 계정 이름·이메일 같은 말을 더 줄 수 있다.
결과에는 찾은 말을 찍지 않고 종류와 파일만 찍는다."""
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("scan_private", here.parent.parent / "mac" / "scripts" / "scan-private.py")
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)
base = sp.needles
EXTRA = None
if "--extra" in sys.argv:
    i = sys.argv.index("--extra")
    EXTRA = Path(sys.argv[i + 1])
    del sys.argv[i:i + 2]


def variants(s: str) -> list[bytes]:
    out = set()
    for v in {s, s.replace("\\", "/"), s.replace("\\", "\\\\"), s.lower()}:
        out.add(v.encode("utf-8"))
        out.add(v.encode("utf-16-le"))
    return sorted(out)


def needles() -> dict[str, list[bytes]]:
    n = base()
    home = os.environ.get("USERPROFILE") or str(Path.home())
    user = os.environ.get("USERNAME") or Path(home).name
    comp = os.environ.get("COMPUTERNAME") or ""
    n["홈 경로"] = sorted(set(n.get("홈 경로", [])) | set(variants(home)))
    n["사용자 이름"] = sorted(set(n.get("사용자 이름", [])) | ({*variants(user)} if len(user) >= 3 else set()))
    if len(comp) >= 4:
        n["컴퓨터 이름"] = sorted(set(n.get("컴퓨터 이름", [])) | set(variants(comp)))
    try:
        ipc = subprocess.run(["ipconfig"], capture_output=True, text=True, timeout=10, errors="replace").stdout
    except Exception:
        ipc = ""
    ips = set(re.findall(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", ipc)) - {"127.0.0.1"}
    n["기기 IP"] = sorted(set(n.get("기기 IP", [])) | {i.encode() for i in ips})
    if EXTRA:
        words = EXTRA.read_text(encoding="utf-8").split("\n")
        n["더 준 말"] = [v for w in words if len(w.strip()) >= 3 for v in variants(w.strip())]
    return n


sp.needles = needles
sys.exit(sp.main())
