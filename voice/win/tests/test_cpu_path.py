"""CPU 받아쓰기: CPU 짧은 길(무음 자르기·창 고르기·시각 토큰 자르기·되풀이 한 번만·다시 읽기 한 번). 모델 없이 돈다.
python3 -m pytest voice/win/tests"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from murdic_win import engine as E

R = E.SAMPLE_RATE


def tone(sec, amp=0.2):
    return (amp * np.sin(2 * np.pi * 200 * np.arange(int(sec * R)) / R)).astype(np.float32)


def test_trim_keeps_speech_and_cuts_tail():
    a = np.concatenate([np.zeros(R), tone(2.0), np.zeros(3 * R)])
    t = E.trim_silence(a)
    assert 2.0 <= len(t) / R <= 2.0 + 0.3 * 2 * E.TRIM_KEEP + 0.31
    assert len(E.trim_silence(np.zeros(R, np.float32))) == R   # 말이 없으면 그대로


def test_collapse_repeat():
    c = E.collapse_repeat
    assert c("멈춰 멈춰 멈춰 멈춰 멈") == "멈춰"
    assert c("계산기 열어줘. 계산기 열어줘. 계산기 열어\ufffd") == "계산기 열어줘."
    assert c("메모장의 회의 시간은 오후 3시라고 적어줘. 메모장의 회의 시간은") == "메모장의 회의 시간은 오후 3시라고 적어줘."
    assert c("계산기 열어줘 계산기 열\ufffd") == "계산기 열어줘"
    assert c("화면 밝기 조금 낮춰줘. 화면 밝기 조금 낮춰줘. 화면 밝기 조금 낮") == "화면 밝기 조금 낮춰줘."
    for t in ("계산기 열어줘.", "크롬 열고 크롬 날씨", "아니 그거 말고 두 번째 거 눌러줘.",
              "메모장에 오늘 할 일 세 가지를 적어줘. 첫째 장보기, 둘째 숙제 검사, 셋째 회의 준비", ""):
        assert c(t) == t


class FakeEngine(E.Engine):
    """모델 없이 transcribe 의 길만 본다. _decode_cpu 결과를 창 길이별로 정해 둔다."""
    def __init__(self, answers):
        self.device, self.answers, self.calls = "cpu", answers, []

    def _decode_cpu(self, clip, hints, window_s):
        self.calls.append(window_s)
        return self.answers[window_s]

    def _long(self, audio, hints):
        self.calls.append(30)
        return "긴 글"


def speech(sec):
    return np.concatenate([np.zeros(int(0.5 * R)), tone(sec), np.zeros(3 * R)]).astype(np.float32)


def test_short_speech_uses_shortest_window_and_no_30s():
    e = FakeEngine({8: ("계산기 열어줘.", "ok")})
    assert e.transcribe(speech(2.0), None, 5) == ("계산기 열어줘.", "short8") and e.calls == [8]


def test_retry_once_one_step_longer_then_stop():
    e = FakeEngine({8: ("", "retry"), 10: ("메모장 켜", "ok")})
    assert e.transcribe(speech(2.0), None, 5) == ("메모장 켜", "retry10") and e.calls == [8, 10]
    e = FakeEngine({8: ("멈춰 멈춰 멈춰", "retry"), 10: ("멈춰 멈춰 멈춰 멈", "retry")})
    assert e.transcribe(speech(1.0), None, 5) == ("멈춰", "retry10") and e.calls == [8, 10]   # 30초로 가지 않는다


def test_window_grows_with_speech_and_long_goes_full():
    e = FakeEngine({10: ("가", "ok")})
    assert e.transcribe(speech(8.0), None, 5)[1] == "short10"
    e = FakeEngine({})
    assert e.transcribe(speech(16.0), None, 5) == ("긴 글", "full")


def test_silent_input_skips_decode():
    e = FakeEngine({})
    assert e.transcribe(np.zeros(R, np.float32), None, 0) == ("", "silent") and e.calls == []


class _Res:
    def __init__(self, ids, score=-0.1, nsp=0.0):
        self.sequences_ids, self.scores, self.no_speech_prob = [ids], [score], nsp


class _Tok:
    eot = 900
    def decode(self, ids):
        return " ".join({1: "계산기", 2: "열어줘."}[i] for i in ids)
    def encode(self, s):
        return [7]


class _Model:
    max_length = 448
    def __init__(self, out):
        self.out, self.limits, self.model = out, [], self
    def feature_extractor(self, a, padding=0):
        return np.zeros((128, len(a) // E.HOP + 1), np.float32)
    def encode(self, f):
        return f
    def get_prompt(self, tok, prev, without_timestamps=True):
        assert without_timestamps
        return [50258, 50264, 50360, 50364]
    def generate(self, enc, prompts, max_length=0, **kw):
        self.limits.append(max_length)
        return [self.out]


def _engine(out):
    import sys, types
    m = types.ModuleType("faster_whisper.transcribe")
    m.get_compression_ratio = lambda t: len(t.encode()) / max(1, len(__import__("zlib").compress(t.encode())))
    sys.modules.setdefault("faster_whisper", types.ModuleType("faster_whisper"))
    sys.modules["faster_whisper.transcribe"] = m
    e = E.Engine.__new__(E.Engine)
    e.device, e.beam_size, e.tokenizer, e.model, e.suppress = "cpu", 1, _Tok(), _Model(out), []
    return e


def test_decode_cpu_collapses_repeat_and_caps_tokens():
    e = _engine(_Res([1, 2, 1, 2, 1, 900]))
    assert e._decode_cpu(tone(2.0), None, 8) == ("계산기 열어줘.", "ok")
    assert e.model.limits == [4 + 20 + 10]   # 프롬프트 4 + 2초 × 10 + 10


def test_decode_cpu_empty_is_retry_and_silence_is_ok():
    assert _engine(_Res([900]))._decode_cpu(tone(1.0), None, 8) == ("", "retry")
    assert _engine(_Res([1, 900], score=-3.0, nsp=0.9))._decode_cpu(tone(1.0), None, 8) == ("", "ok")
