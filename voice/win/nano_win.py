"""해조 윈도우 받아쓰기: cohere-transcribe-2.0-nano-ko-mobile(ONNX 4비트, CPU).

설치 파일이 모델 세 파일(encoder.onnx·decoder.onnx·vocab.json)을 voice\\nano\\ 에 넣는다. 받지 않는다.
murdic 윈도우 엔진(Whisper)의 Engine 과 부르는 꼴이 같다: transcribe(audio, hints, windows) -> (글, 길).
그래서 murdic_win.engine.Pipeline(무음 판정·헛글 거르기·용어 고치기·글 다듬기)을 그대로 앞뒤에 쓴다.

- 16kHz 모노 float32 로 넣는다(read_wav → to_mono_16k).
- 앞뒤 무음을 자른다(머딕 0.3초 RMS, 말 앞뒤 0.9초는 남김). 30초가 넘으면 조용한 자리에서 나눠 읽고 잇는다(모델 한도 35초).
- 끝 표시(EOS)가 안 나오거나 같은 말이 되풀이되면 앞뒤에 무음을 붙여 한 번만 다시 읽는다.
  그래도 끝 표시가 없으면 EngineError(브레인이 「음성 받아쓰기에 실패했습니다」로 알린다). 되풀이만 남았으면 한 번만 남긴다.
- 스레드는 물리 코어 수와 4 중 작은 것. 힌트(hints.txt)는 nano 에 넣을 자리가 없어 쓰지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import zlib
from pathlib import Path

import numpy as np

from murdic_win.engine import SAMPLE_RATE, EngineError, collapse_repeat
from murdic_win.postprocess import WINDOW, VoiceActivityDetector

MODEL_FILES = ("encoder.onnx", "decoder.onnx", "vocab.json")
MAX_MODEL_S = 35.0          # 모델 한도
SPLIT_S = 30.0              # 이보다 길면 나눈다
MIN_PIECE_S = 15.0          # 나눌 자리는 앞 조각이 이 길이를 넘는 곳에서 찾는다
RETRY_PAD_S = 0.5           # 다시 읽을 때 앞뒤에 붙이는 무음
MIN_SAMPLES = 4000          # 모델이 받는 가장 짧은 길이(0.25초). 짧으면 뒤를 0으로 채운다
MAX_TOKENS = 500
TRIM_KEEP = 3               # 무음을 자를 때 말 앞뒤로 남기는 0.3초 덩어리 수(0.9초). 1(0.3초)이면 합성 30문장에서
                            # 틀린 글자가 13 → 19 로 늘었다(말 끝 「줘」가 「주어」로). 3 이면 0.9초보다 긴 꼬리만 자른다.
REPEAT_RATIO = 2.4          # zlib 압축비가 이보다 크면 되풀이로 본다(Whisper 기본 문턱)


def model_dir() -> Path:
    """OSD_NANO_DIR 이 있으면 그것, 없으면 이 파일 옆 ..\\nano(설치 폴더 voice\\nano)."""
    d = os.environ.get("OSD_NANO_DIR")
    return Path(d) if d else Path(__file__).resolve().parent.parent / "nano"


def model_ready(d=None) -> bool:
    d = Path(d) if d else model_dir()
    return all((d / n).is_file() and (d / n).stat().st_size > 0 for n in MODEL_FILES)


def physical_cores() -> int:
    """물리 코어 수. 윈도우는 GetLogicalProcessorInformationEx(RelationProcessorCore)로 센다. 못 세면 논리 코어의 절반."""
    if sys.platform == "win32":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            size = ctypes.c_ulong(0)
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
                n, off = 0, 0
                while off < size.value:
                    rel = int.from_bytes(buf.raw[off:off + 4], "little")
                    ln = int.from_bytes(buf.raw[off + 4:off + 8], "little")
                    n += rel == 0
                    off += ln or size.value
                if n:
                    return n
        except Exception:
            pass
    return max(1, (os.cpu_count() or 2) // 2)


def threads() -> int:
    v = os.environ.get("OSD_VOICE_THREADS")
    if v and v.isdigit() and int(v) > 0:
        return int(v)
    return max(1, min(4, physical_cores()))


def decode_tokens(vocab, ids) -> str:
    buf = bytearray()
    for i in ids:
        s = vocab[i]
        if re.fullmatch(r"<0x[0-9a-fA-F]{2}>", s):
            buf.append(int(s[3:5], 16))
        else:
            buf.extend(s.replace("\u2581", " ").encode())
    return buf.decode("utf-8", "replace").strip()


def trim_silence(audio, keep=TRIM_KEEP):
    """앞뒤 무음을 0.3초 덩어리 VAD(머딕 RMS, 지금 규칙)로 자른다. 말 앞뒤로 keep 덩어리를 남긴다. 말이 없으면 그대로."""
    vad = VoiceActivityDetector()
    flags = [vad.has_speech(audio[i:i + WINDOW]) for i in range(0, len(audio), WINDOW)]
    if not any(flags):
        return audio
    first = flags.index(True)
    last = len(flags) - 1 - flags[::-1].index(True)
    return audio[max(0, (first - keep) * WINDOW):min(len(audio), (last + 1 + keep) * WINDOW)]


def is_repeat(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if collapse_repeat(t) != t:
        return True
    b = t.encode("utf-8")
    return len(b) >= 40 and len(b) / len(zlib.compress(b)) > REPEAT_RATIO


def split_points(audio, max_s=SPLIT_S, min_s=MIN_PIECE_S):
    """max_s 초가 넘는 소리를 조용한 자리(0.3초 덩어리 중 RMS 가 가장 작은 곳)에서 나눈다. 나눌 자리(샘플 번호) 목록."""
    rate = SAMPLE_RATE
    cuts, start = [], 0
    n = len(audio)
    while n - start > max_s * rate:
        lo, hi = start + int(min_s * rate), start + int(max_s * rate)
        best, best_rms = hi, None
        for i in range(lo, hi - WINDOW + 1, WINDOW // 2):
            w = audio[i:i + WINDOW]
            r = float(np.sqrt(np.mean(np.square(w, dtype=np.float64))))
            if best_rms is None or r < best_rms:
                best, best_rms = i + WINDOW // 2, r
        cuts.append(best)
        start = best
    return cuts


class NanoEngine:
    """모델을 한 번 올려 두고 쓴다. `transcribe` 는 한 번에 한 스레드에서 부른다(hejo_voice_win 의 잠금)."""

    device = "cpu"

    def __init__(self, directory=None, cpu_threads=None, session_factory=None):
        started = time.perf_counter()
        self.directory = Path(directory) if directory else model_dir()
        self.threads = cpu_threads or threads()
        if session_factory is None:
            if not model_ready(self.directory):
                raise EngineError(f"받아쓰기 모델 파일이 없습니다: {self.directory}")
            session_factory = self._ort_sessions
        vocab = json.loads((self.directory / "vocab.json").read_text(encoding="utf-8"))
        self.tokens, self.prompt, self.eos = vocab["tokens"], vocab["prompt"], vocab["eos"]
        self.encoder, self.decoder = session_factory(self.directory, self.threads)
        self.load_ms = round((time.perf_counter() - started) * 1000)

    @staticmethod
    def _ort_sessions(directory, n):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = n
        o.inter_op_num_threads = 1
        o.enable_mem_pattern = False
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")
        mk = lambda name: ort.InferenceSession(str(Path(directory) / name), o, providers=["CPUExecutionProvider"])
        return mk("encoder.onnx"), mk("decoder.onnx")

    @property
    def label(self):
        return f"CPU ({self.threads}스레드, nano)"

    def warm(self):
        """작은 잡음 0.5초를 한 번 읽어 첫 받아쓰기의 늦음을 미리 치른다."""
        rng = np.random.default_rng(0)
        try:
            self._read(rng.normal(0, 0.01, SAMPLE_RATE // 2).astype(np.float32))
        except Exception:
            pass

    def _read(self, a):
        """조각 하나를 읽는다. (글, 끝 표시가 나왔나)."""
        a = np.asarray(a, np.float32)
        if len(a) < MIN_SAMPLES:
            a = np.pad(a, (0, MIN_SAMPLES - len(a)))
        if len(a) > MAX_MODEL_S * SAMPLE_RATE:
            raise EngineError("조각이 모델 한도(35초)보다 깁니다")
        if float(np.max(np.abs(a))) < 1e-7:
            return "", True
        cross, = self.encoder.run(None, {"audio": a})
        past = np.empty((8, 1, 4, 0, 128), np.float32)
        ids = np.array([self.prompt], np.int64)
        out = []
        for _ in range(min(MAX_TOKENS, 12 + len(a) // 1000)):
            y, past = self.decoder.run(None, {"ids": ids, "past": past, "cross": cross})
            t = int(np.asarray(y).argmax())
            if t == self.eos:
                return decode_tokens(self.tokens, out), True
            out.append(t)
            ids = np.array([[t]], np.int64)
        return decode_tokens(self.tokens, out), False

    def _piece(self, clip):
        """조각 하나: 끝 표시가 없거나 되풀이면 앞뒤 무음을 붙여 한 번만 다시 읽는다. (글, 다시 읽었나)."""
        text, eos = self._read(clip)
        if eos and not is_repeat(text):
            return text, False
        pad = np.zeros(int(RETRY_PAD_S * SAMPLE_RATE), np.float32)
        text2, eos2 = self._read(np.concatenate([pad, clip, pad]))
        if eos2 and not is_repeat(text2):
            return text2, True
        if not eos and not eos2:
            raise EngineError("받아쓰기 끝을 찾지 못했습니다(두 번 읽음)")
        best = text2 if eos2 else text
        return collapse_repeat(best), True

    def transcribe(self, audio, hints=None, windows=None):
        """(글, 길) 을 돌려준다. 길: silent | nano | retry | split<N>. hints 는 쓰지 않는다."""
        if windows is None:
            from murdic_win.postprocess import speech_windows
            windows = speech_windows(audio)
        if not windows:
            return "", "silent"
        clip = trim_silence(np.asarray(audio, np.float32))
        cuts = split_points(clip)
        bounds = [0, *cuts, len(clip)]
        texts, retried = [], False
        for s, e in zip(bounds, bounds[1:]):
            t, r = self._piece(clip[s:e])
            retried |= r
            if t:
                texts.append(t)
        route = f"split{len(bounds) - 1}" if cuts else ("retry" if retried else "nano")
        return " ".join(texts).strip(), route


__all__ = ["NanoEngine", "model_dir", "model_ready", "threads", "split_points", "is_repeat"]
