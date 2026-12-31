# brain/src/hejo/voice.py 로 복사해 쓰는 한 파일(W2가 넣는다). voice/ 폴더를 경로에 더해 구현을 불러온다.
# 윈도우는 voice/win 의 murdic 윈도우 엔진(Whisper small)을 쓴다. 맥 경로는 그대로다.
import os, sys
_V = os.environ.get("OSD_VOICE_DIR", str(__import__("pathlib").Path(__file__).resolve().parents[3] / "voice"))
if _V not in sys.path:
    sys.path.insert(0, _V)
if sys.platform == "win32":
    _W = os.path.join(_V, "win")
    if _W not in sys.path:
        sys.path.insert(0, _W)
    from hejo_voice_win import transcribe, warmup, close, VoiceError, check_wav  # noqa: E402,F401
    probe = talk_down = None   # 윈도우는 건드리지 않는다
    try:   # 모델을 다 올렸는지(옛 voice 폴더면 없다 → 늘 준비된 것으로 본다)
        from hejo_voice_win import ready  # noqa: E402,F401
    except ImportError:
        ready = None
else:
    from hejo_voice import transcribe, warmup, close, VoiceError, check_wav  # noqa: E402,F401
    try:   # 머딕 엔진 같이 쓰기(voice-share). 옛 voice 폴더면 없다
        from hejo_voice import probe, talk_down  # noqa: E402,F401
    except ImportError:
        probe = talk_down = None
    ready = None
