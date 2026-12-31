import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    # 실제 소켓·실행 기록 자리를 건드리지 않는다. AF_UNIX 경로 길이 때문에 짧은 임시 폴더를 쓴다.
    tmp = tempfile.gettempdir()
    if len(os.fsencode(tmp)) > 80 and os.path.isdir("/tmp"):
        tmp = "/tmp"
    d = Path(tempfile.mkdtemp(prefix="hejo", dir=tmp))
    monkeypatch.setenv("HEJO_SOCK", str(d / "a.sock"))
    monkeypatch.setenv("HEJO_RUNS", str(d / "runs"))
    yield d
