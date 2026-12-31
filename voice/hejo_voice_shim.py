# brain/src/hejo/voice.py 로 복사해 쓰는 한 파일(W2가 넣는다). voice/ 폴더를 경로에 더해 구현을 불러온다.
import os, sys
_V = os.environ.get("OSD_VOICE_DIR", str(__import__("pathlib").Path(__file__).resolve().parent))
if _V not in sys.path:
    sys.path.insert(0, _V)
from hejo_voice import transcribe, warmup, close, VoiceError, check_wav  # noqa: E402,F401
try:   # 머딕 엔진 같이 쓰기(voice-share). 옛 voice 폴더면 없다
    from hejo_voice import probe, talk_down  # noqa: E402,F401
except ImportError:
    probe = talk_down = None
