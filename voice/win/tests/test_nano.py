"""nano 받아쓰기 엔진: 나누기·다시 읽기 한 번·되풀이·무음·부르는 꼴. 모델 없이 가짜 세션으로 돈다.
python3 -m pytest voice/win/tests"""
import json, os, sys, wave
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import numpy as np
import pytest

import nano_win as N
from murdic_win.engine import EngineError

R = 16000
TOKENS = ["<pad>", "<eos>", "<p>", "\u2581계산기", "\u2581열어", "줘", "\u2581멈춰", "\u2581메모장"]
EOS = 1


def tone(sec, amp=0.2):
    return (amp * np.sin(2 * np.pi * 200 * np.arange(int(sec * R)) / R)).astype(np.float32)


class FakeEnc:
    def __init__(self):
        self.lengths = []

    def run(self, _, feed):
        self.lengths.append(len(feed["audio"]))
        return [np.zeros((1, 4, 8), np.float32)]


class FakeDec:
    """reads: 읽기마다 낼 토큰 목록. None 을 끝에 두지 않으면 끝 표시(EOS)를 낸다. 'loop' 이면 끝 표시 없이 같은 토큰."""

    def __init__(self, reads):
        self.reads, self.n, self.pos = list(reads), -1, 0

    def run(self, _, feed):
        if feed["past"].shape[3] == 0:
            self.n, self.pos = self.n + 1, 0
        plan = self.reads[min(self.n, len(self.reads) - 1)]
        if plan == "loop":
            t = 6
        else:
            t = plan[self.pos] if self.pos < len(plan) else EOS
        self.pos += 1
        y = np.zeros((1, 1, len(TOKENS)), np.float32)
        y[0, 0, t] = 1
        past = np.zeros((8, 1, 4, feed["past"].shape[3] + 1, 128), np.float32)
        return y, past


def engine(tmp_path, reads):
    (tmp_path / "vocab.json").write_text(json.dumps({"tokens": TOKENS, "prompt": [2], "eos": EOS}), encoding="utf-8")
    enc, dec = FakeEnc(), FakeDec(reads)
    e = N.NanoEngine(directory=tmp_path, cpu_threads=2, session_factory=lambda d, n: (enc, dec))
    return e, enc, dec


def test_plain_read(tmp_path):
    e, enc, dec = engine(tmp_path, [[3, 4, 5]])
    a = np.concatenate([np.zeros(2 * R), tone(2.0), np.zeros(3 * R)])
    text, route = e.transcribe(a)
    assert text == "계산기 열어줘" and route == "nano" and len(enc.lengths) == 1
    assert 2.0 + 2 * 0.9 <= enc.lengths[0] / R <= 2.0 + 2 * 0.9 + 0.6   # 앞뒤 무음을 자르고 0.9초씩 남겼다


def test_silent_does_not_run_model(tmp_path):
    e, enc, _ = engine(tmp_path, [[3]])
    assert e.transcribe(np.zeros(2 * R, np.float32)) == ("", "silent")
    assert enc.lengths == []


def test_no_eos_reads_once_more_with_padding(tmp_path):
    e, enc, dec = engine(tmp_path, ["loop", [7]])
    text, route = e.transcribe(tone(1.5))
    assert text == "메모장" and route == "retry" and len(enc.lengths) == 2
    assert enc.lengths[1] == enc.lengths[0] + 2 * int(N.RETRY_PAD_S * R)   # 앞뒤 무음을 붙였다


def test_no_eos_twice_fails(tmp_path):
    e, enc, _ = engine(tmp_path, ["loop", "loop"])
    with pytest.raises(EngineError):
        e.transcribe(tone(1.5))
    assert len(enc.lengths) == 2   # 한 번만 다시 읽는다


def test_repeat_twice_keeps_one(tmp_path):
    e, enc, _ = engine(tmp_path, [[6, 6, 6, 6], [6, 6, 6]])
    text, route = e.transcribe(tone(1.5))
    assert text == "멈춰" and route == "retry" and len(enc.lengths) == 2


def test_repeat_then_clean(tmp_path):
    e, _, _ = engine(tmp_path, [[3, 4, 5, 3, 4, 5, 3, 4, 5], [3, 4, 5]])
    assert e.transcribe(tone(1.5)) == ("계산기 열어줘", "retry")


def test_long_audio_split_at_quiet_spots(tmp_path):
    # 말 20초 · 쉼 1초 · 말 20초 · 쉼 1초 · 말 20초 = 62초 → 세 조각, 조각마다 35초 아래
    a = np.concatenate([tone(20), np.zeros(R), tone(20), np.zeros(R), tone(20)])
    cuts = N.split_points(a)
    bounds = [0, *cuts, len(a)]
    assert len(cuts) == 2 and all(e - s <= N.SPLIT_S * R for s, e in zip(bounds, bounds[1:]))
    for c in cuts:   # 조용한 자리에서 나눴다
        assert np.max(np.abs(a[c - 800:c + 800])) < 0.01
    e, enc, _ = engine(tmp_path, [[3], [4], [7]])
    text, route = e.transcribe(a)
    assert text == "계산기 열어 메모장" and route == "split3" and len(enc.lengths) == 3
    assert max(enc.lengths) <= N.MAX_MODEL_S * R


def test_short_clip_padded(tmp_path):
    e, enc, _ = engine(tmp_path, [[3]])
    e._read(tone(0.1))
    assert enc.lengths == [N.MIN_SAMPLES]


def test_threads_capped():
    assert 1 <= N.threads() <= 4


def test_model_ready(tmp_path):
    assert not N.model_ready(tmp_path)
    for f in N.MODEL_FILES:
        (tmp_path / f).write_bytes(b"x")
    assert N.model_ready(tmp_path)


def _wav(path, a):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(R)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


def test_voice_win_call_shape(tmp_path, monkeypatch):
    """hejo_voice_win: transcribe·warmup·ready·close 와 돌려주는 값. 무음은 「음성이 무음이다」 VoiceError."""
    import hejo_voice_win as V
    from murdic_win.engine import Pipeline
    e, _, _ = engine(tmp_path, [[3, 4, 5]])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    V.close()
    V._pipe = Pipeline(directory=tmp_path, engine=e, preset="none")
    assert V.ready()
    f = tmp_path / "a.wav"; _wav(f, np.concatenate([np.zeros(R // 2), tone(1.5), np.zeros(R // 2)]))
    r = V.transcribe(f)
    assert r["text"].startswith("계산기 열어줘") and r["device"] == "cpu" and r["route"] == "nano" and isinstance(r["ms"], float)
    q = tmp_path / "q.wav"; _wav(q, np.zeros(R))   # 최댓값 0 → check_wav 무음
    with pytest.raises(V.VoiceError, match="무음"):
        V.transcribe(q)
    lo = tmp_path / "lo.wav"; _wav(lo, tone(1.0, amp=0.006))   # 최댓값은 넘지만 음량이 문턱 아래
    with pytest.raises(V.VoiceError, match="무음"):
        V.transcribe(lo)
    V.close()
    assert not V.ready()
