"""시험용 가짜 음성: warmup 이 자식 프로세스(sleep)를 띄우고 pid 를 파일에 적는다. 모델은 올리지 않는다."""
import os, subprocess

_proc = None


class VoiceError(RuntimeError):
    pass


def check_wav(path):
    return {}


def warmup():
    global _proc
    _proc = subprocess.Popen(["sleep", "120"], stdin=subprocess.DEVNULL)
    open(os.environ["OSD_FAKE_CHILD_PID"], "w").write(str(_proc.pid))
    return 1.0


def transcribe(path):
    return {"text": "가짜", "ms": 1}


def close():
    if _proc and _proc.poll() is None:
        _proc.terminate()
