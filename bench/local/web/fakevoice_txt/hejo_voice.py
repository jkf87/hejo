"""FIX_kormolive_1 가짜 받아쓰기: 녹음 파일 대신 글 파일(.txt)을 읽어 돌려준다. 모델은 올리지 않는다."""


class VoiceError(RuntimeError):
    pass


def check_wav(path):
    return {}


def warmup():
    return 0.0


def probe():
    return {"fake": True}


def talk_down():
    return {"fake": True}


def transcribe(path):
    with open(path, encoding="utf-8") as f:
        return {"text": f.read().strip(), "ms": 1}


def close():
    pass
