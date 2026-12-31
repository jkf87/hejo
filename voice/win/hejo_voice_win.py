"""해조 음성(윈도우): nano(cohere-transcribe-2.0-nano-ko-mobile, ONNX CPU)를 브레인 안에서 한 번 올려 두고 쓴다.

맥(hejo_voice: murdic cohere2_ko)과 부르는 꼴이 같다.
    transcribe("a.wav") -> {"text": str, "ms": float, "raw", "device", "route"}
모델은 설치 파일이 넣은 voice\\nano\\ 에서 읽는다(OSD_NANO_DIR 로 바꿀 수 있다). 받지 않는다.
앞뒤(무음 판정·헛글 거르기·용어 고치기·글 다듬기)는 murdic 윈도우 엔진의 Pipeline 을 그대로 쓴다.
머딕 설정·용어(%APPDATA%\\murdic)는 있으면 읽기만 한다. 소리는 이 PC 밖으로 보내지 않는다.
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from hejo_voice import VoiceError, check_wav  # noqa: E402  같은 오류 꼴과 WAV 검사를 쓴다

SILENT = "음성이 무음이다"   # 브레인이 이 말을 보고 「마이크에서 소리가 들어오지 않았습니다」로 알린다(check_wav 와 같은 말)

_lock = threading.Lock()
_pipe = None
load_ms = 0.0
device = ""


def _pipeline():
    global _pipe, load_ms, device
    with _lock:
        if _pipe is None:
            t0 = time.perf_counter()
            try:
                from murdic_win.engine import Pipeline
                from nano_win import NanoEngine
                eng = NanoEngine()
                eng.warm()
                _pipe = Pipeline(engine=eng)
            except Exception as e:
                raise VoiceError(f"받아쓰기 모델을 올리지 못했다: {e}") from e
            load_ms = round((time.perf_counter() - t0) * 1000, 1)
            device = eng.device
        return _pipe


def ready() -> bool:
    """모델을 다 올렸는가. 올리는 중이면 브레인이 「받아쓰기 준비 중」을 보인다."""
    return _pipe is not None


def warmup() -> float:
    _pipeline()
    return load_ms


def transcribe(path) -> dict:
    check_wav(path)
    p = _pipeline()
    t0 = time.perf_counter()
    try:
        with _lock:
            r = p.run(str(path))
    except Exception as e:
        raise VoiceError(f"받아쓰기 실패: {e}") from e
    if r.get("route") == "silent":   # 최댓값은 넘었지만 말소리 음량인 0.3초 덩어리가 하나도 없다(머딕 규칙)
        raise VoiceError(f"{SILENT}(말소리 음량 없음): {path}")
    return {"text": r["text"], "ms": round((time.perf_counter() - t0) * 1000, 1), "raw": r.get("raw", ""),
            "device": r.get("device", ""), "route": r.get("route", "")}


def close():
    global _pipe
    with _lock:
        _pipe = None
