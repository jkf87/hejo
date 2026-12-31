# 가져온 코드: murdic (MIT, LICENSE.murdic), 저장소 murdic-pr1 브랜치 windows @ ce1a235f96cfba6360ee906ef18f4593b03fc053, 같은 경로의 파일.
# 해조에서 고친 곳은 「hejo:」 주석으로 표시한다.
"""Local Korean transcription with faster-whisper (CTranslate2) and shared cleanup.

Whisper encodes a fixed 30 s window, so a 5 s utterance pays for 25 s of padding.
CTranslate2 accepts a shorter mel window. On CPU, the short path sizes the window
to the speech (at least 15 s), which roughly halves the full-window time
(see docs/windows-engine.md). Low-confidence or repetitive results and long
recordings use faster-whisper's standard 30 s transcription instead.

해조(CPU 받아쓰기 빠르게): CPU 에서는 말 앞뒤 무음을 잘라 창을 CPU_STEPS 중 가장 짧은 것으로 고른다.
15초보다 짧은 창은 빈 자리에서 같은 말을 되풀이해 지어내기 쉽다(i7-12700 CPU, 8초 창에서 18개 중 6개). 그래서 토큰 수를
소리 길이에 맞춰 묶고(되풀이가 길어지지 않게), 되풀이는 한 번만 남긴다. 그래도 비었거나 되풀이가 남으면
한 단계 긴 창(최대 15초)으로 한 번만 다시 읽는다. CPU 의 짧은 말은 30초 창으로 가지 않는다.
"""
import logging
import math
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

from dictate.cleanup import clean

from . import paths
from .postprocess import build_prompt, filter_transcript, parse_terms, speech_windows

# Murmur's decoding settings (core/src/murmur/stt.py, docs/STT_TUNING.md §1).
# mlx_whisper decodes greedily at temperature 0, so beam_size is 1 here too.
DECODE = dict(beam_size=1, best_of=1, temperature=0.0, condition_on_previous_text=False,
              no_speech_threshold=0.6, compression_ratio_threshold=1.8, log_prob_threshold=-1.0)

SAMPLE_RATE = 16000
HOP = 160                 # mel frames are 10 ms apart
MIN_FRAMES = 1500         # 15 s; 10 s windows sometimes dropped a sentence period
MARGIN_FRAMES = 300       # at least 3 s of trailing padding after the speech
MAX_SHORT_SECONDS = 25.0
QUIET_DB = -65.0          # same quiet-input threshold as the macOS app
# hejo: CPU 짧은 길(i7-12700 CPU 에서 잰 값은 저장소의 win/bench 받아쓰기 재기 기록)
CPU_STEPS = (8, 10, 15)      # 창 길이(초). 말 + CPU_MARGIN_S 가 들어가는 가장 짧은 것. 6초 창은 글이 틀렸다(「메모짱」)
CPU_MARGIN_S = 1.0           # 자른 말 뒤에 남기는 빈 자리
TRIM_KEEP = 1                # 무음을 자를 때 말 앞뒤로 남기는 0.3초 덩어리 수
TOKENS_PER_S = 10            # 소리 1초에 토큰 상한(한국어 명령은 잰 값 최대 5.3)
log = logging.getLogger("murdic.engine")


class EngineError(RuntimeError):
    pass


def add_cuda_dll_dirs():
    added = []
    for folder in paths.cuda_dirs():
        try:
            os.add_dll_directory(str(folder))
        except OSError:
            continue
        os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
        added.append(folder)
    return added


def cuda_ready():
    """True when an NVIDIA GPU and loadable cuBLAS DLLs are present.

    CTranslate2 loads cuBLAS lazily, so probe it here rather than failing in
    the middle of the first dictation."""
    import ctranslate2
    try:
        if ctranslate2.get_cuda_device_count() < 1:
            return False
    except Exception:
        return False
    import ctypes
    try:
        for name in ("cublasLt64_12.dll", "cublas64_12.dll"):
            ctypes.WinDLL(name)
    except OSError:
        return False
    return True


def physical_cores():
    # Hyper-threads did not help int8 decoding here (6 threads beat 12 on a Ryzen 5 3600).
    return max(2, min(8, (os.cpu_count() or 4) // 2))


def resolve_model(progress=None):
    # hejo: murdic 이 받아 둔 모델을 읽기만 한다. 없으면 받지 않고 알린다(C: 에 큰 파일을 받지 않는다).
    found = paths.bundled_model()
    if found:
        return str(found)
    raise EngineError("murdic 모델이 없습니다: murdic 윈도우판을 한 번 켜서 Whisper small 을 받으세요 "
                      f"({paths.model_dir()})")


def to_mono_16k(samples, rate, channels=1):
    """Mix interleaved float samples to mono and resample to 16 kHz."""
    audio = np.asarray(samples, np.float32).reshape(-1, channels).mean(axis=1)
    if rate == SAMPLE_RATE or len(audio) == 0:
        return audio.astype(np.float32)
    if rate % SAMPLE_RATE == 0:  # 32/48/96 kHz: average each group (a simple low-pass)
        step = rate // SAMPLE_RATE
        return audio[:len(audio) // step * step].reshape(-1, step).mean(axis=1).astype(np.float32)
    count = int(round(len(audio) * SAMPLE_RATE / rate))
    return np.interp(np.arange(count) * rate / SAMPLE_RATE, np.arange(len(audio)), audio).astype(np.float32)


def read_wav(path):
    """Return float32 mono 16 kHz samples from a PCM WAV file."""
    if not Path(path).exists():
        raise FileNotFoundError(f"오디오 파일이 없습니다: {path}")
    with wave.open(str(path), "rb") as wav:
        channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    if len(frames) % (channels * width):
        raise ValueError("Incomplete WAV data")
    if width == 2:
        samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768
    elif width == 1:
        samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128) / 128
    elif width == 3:
        raw = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        value = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
        samples = np.where(value >= 1 << 23, value - (1 << 24), value).astype(np.float32) / (1 << 23)
    elif width == 4:
        samples = np.frombuffer(frames, dtype="<i4").astype(np.float32) / (1 << 31)
    else:
        raise ValueError(f"지원하지 않는 WAV 형식입니다 ({width * 8}-bit)")
    return to_mono_16k(samples, rate, channels)


def level_db(samples):
    if len(samples) == 0:
        return -160.0
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return 20 * math.log10(max(rms, 1e-8))


class Engine:
    """Loads Whisper once; `transcribe` is called from one worker thread at a time."""

    def __init__(self, device="auto", model_path=None, cpu_threads=None, progress=None):
        add_cuda_dll_dirs()
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import Tokenizer
        from faster_whisper.transcribe import get_suppressed_tokens

        path = model_path or resolve_model(progress)
        candidates = []
        if device in ("auto", "cuda") and cuda_ready():
            candidates.append(("cuda", "float16"))
        elif device == "cuda":
            log.warning("CUDA requested but no GPU/cuBLAS available; using CPU")
        if device in ("auto", "cpu", "cuda"):
            candidates.append(("cpu", "int8"))
        errors = []
        self.beam_size = DECODE["beam_size"]
        self.threads = cpu_threads or physical_cores()
        for dev, compute in candidates:
            try:
                started = time.perf_counter()
                self.model = WhisperModel(path, device=dev, compute_type=compute,
                                          cpu_threads=self.threads)
                self.device, self.compute_type = dev, compute
                self.tokenizer = Tokenizer(self.model.hf_tokenizer, True, task="transcribe", language="ko")
                self.suppress = list(get_suppressed_tokens(self.tokenizer, [-1]))
                self._decode(np.zeros(SAMPLE_RATE, np.float32), None)  # loads GPU kernels/cuBLAS now
                self.load_ms = round((time.perf_counter() - started) * 1000)
                log.info("Whisper small ready on %s/%s in %d ms", dev, compute, self.load_ms)
                return
            except Exception as error:  # e.g. cuBLAS present but the driver is too old
                errors.append(f"{dev}: {error}")
                log.warning("Could not use %s: %s", dev, error)
        raise EngineError("Whisper 모델을 불러올 수 없습니다. " + "; ".join(errors))

    @property
    def label(self):
        return "GPU (CUDA)" if self.device == "cuda" else f"CPU ({self.threads}스레드)"

    def transcribe(self, audio, hints=None, windows=None):
        """Return (raw text, decoding path) for one utterance.

        Like dictate/backend.py, nothing is transcribed unless Murmur's VAD finds
        speech in at least one 0.3 s window."""
        if windows is None:
            windows = speech_windows(audio)
        if not windows:
            return "", "silent"
        if self.device == "cpu":   # hejo: 끝 무음 자르기 + 짧은 창 + 한 번만 다시 읽기
            clip = trim_silence(audio)
            need = len(clip) / SAMPLE_RATE + CPU_MARGIN_S
            steps = [w for w in CPU_STEPS if w >= need]
            if steps:
                text, state = self._decode_cpu(clip, hints, steps[0])
                if state != "retry":
                    return text, f"short{steps[0]}"
                if len(steps) > 1:
                    log.info("Short decode empty or repetitive: reading again with a %d s window", steps[1])
                    text2, state2 = self._decode_cpu(clip, hints, steps[1])
                    return (text2 if state2 != "retry" else collapse_repeat(text2) or collapse_repeat(text)), f"retry{steps[1]}"
                return collapse_repeat(text), f"short{steps[0]}"
            return self._long(audio, hints), "full"
        if len(audio) / SAMPLE_RATE <= MAX_SHORT_SECONDS:
            text, trusted = self._decode(audio, hints)
            if trusted:
                return text, "short" if self.device == "cpu" else "direct"
        return self._long(audio, hints), "full"

    def _decode_cpu(self, clip, hints, window_s):
        """CPU 짧은 창 한 번 읽기. ("글", "ok" | "retry") 를 돌려준다. retry = 비었거나 같은 말이 되풀이됨."""
        from faster_whisper.transcribe import get_compression_ratio
        frames = int(window_s * 100)
        padded = np.zeros(frames * HOP, np.float32)
        padded[:len(clip)] = clip[:frames * HOP]
        features = self.model.feature_extractor(padded, padding=0)[:, :frames]
        encoded = self.model.encode(features)
        previous = self.tokenizer.encode(" " + hints.strip()) if hints else []
        # 시각 토큰은 켜지 않는다(6초 창에서 켜 보니 다시 읽기가 잦아 7~9초가 걸렸다)
        prompt = self.model.get_prompt(self.tokenizer, previous, without_timestamps=True)
        clip_s = len(clip) / SAMPLE_RATE
        limit = min(self.model.max_length, len(prompt) + math.ceil(TOKENS_PER_S * clip_s) + 10)
        result = self.model.model.generate(
            encoded, [prompt], beam_size=self.beam_size, patience=1, length_penalty=1,
            max_length=limit, return_scores=True, return_no_speech_prob=True,
            suppress_blank=True, suppress_tokens=self.suppress)[0]
        words = [t for t in result.sequences_ids[0] if t < self.tokenizer.eot]
        avg_logprob = result.scores[0] * len(words) / (len(words) + 1)
        if (result.no_speech_prob > DECODE["no_speech_threshold"]
                and avg_logprob < DECODE["log_prob_threshold"]):
            return "", "ok"   # Whisper 의 무음 규칙(머딕 문턱)
        text = collapse_repeat(self.tokenizer.decode(words).strip())
        if not text:
            return text, "retry"
        if get_compression_ratio(text) > DECODE["compression_ratio_threshold"] or collapse_repeat(text) != text:
            return text, "retry"   # 잘라도 되풀이가 남았다
        return text, "ok"

    def _decode(self, clip, hints):
        from faster_whisper.transcribe import get_compression_ratio
        needed = math.ceil(len(clip) / HOP)
        if self.device == "cuda":
            frames = 3000   # the full window costs little on a GPU
        else:
            frames = min(3000, max(MIN_FRAMES, math.ceil((needed + MARGIN_FRAMES) / 100) * 100))
        padded = np.zeros(frames * HOP, np.float32)
        padded[:len(clip)] = clip[:frames * HOP]
        features = self.model.feature_extractor(padded, padding=0)[:, :frames]
        encoded = self.model.encode(features)
        previous = self.tokenizer.encode(" " + hints.strip()) if hints else []
        prompt = self.model.get_prompt(self.tokenizer, previous, without_timestamps=True)
        result = self.model.model.generate(
            encoded, [prompt], beam_size=self.beam_size, patience=1, length_penalty=1,
            max_length=self.model.max_length, return_scores=True, return_no_speech_prob=True,
            suppress_blank=True, suppress_tokens=self.suppress)[0]
        tokens = [t for t in result.sequences_ids[0] if t < self.tokenizer.eot]
        text = self.tokenizer.decode(tokens).strip()
        avg_logprob = result.scores[0] * len(tokens) / (len(tokens) + 1)
        # Whisper's silence rule with Murmur's thresholds.
        if (result.no_speech_prob > DECODE["no_speech_threshold"]
                and avg_logprob < DECODE["log_prob_threshold"]):
            return "", True
        # Anything Murmur's thresholds would flag is decoded again exactly as Murmur
        # does (30 s window), so only clean short-window results differ in path.
        trusted = (bool(text) and avg_logprob >= DECODE["log_prob_threshold"]
                   and get_compression_ratio(text) <= DECODE["compression_ratio_threshold"])
        if not trusted:
            log.info("Short decode flagged (logprob %.2f): using the 30 s window", avg_logprob)
        return text, trusted

    def _long(self, audio, hints):
        """faster-whisper's standard transcription with Murmur's decoding settings."""
        segments, _ = self.model.transcribe(audio, language="ko", initial_prompt=hints or None,
                                            vad_filter=False, **DECODE)
        return "".join(segment.text for segment in segments).strip()


def trim_silence(audio):
    """앞뒤 무음을 0.3초 덩어리 VAD(머딕 RMS)로 자른다. 말 앞뒤로 TRIM_KEEP 덩어리를 남긴다."""
    from .postprocess import VoiceActivityDetector, WINDOW
    vad = VoiceActivityDetector()
    flags = [vad.has_speech(audio[i:i + WINDOW]) for i in range(0, len(audio), WINDOW)]
    if not any(flags):
        return audio
    first = flags.index(True)
    last = len(flags) - 1 - flags[::-1].index(True)
    return audio[max(0, (first - TRIM_KEEP) * WINDOW):min(len(audio), (last + 1 + TRIM_KEEP) * WINDOW)]


def collapse_repeat(text):
    """같은 말이 잇달아 되풀이되면(「멈춰 멈춰 멈춰」, 「A. A. A」) 한 번만 남긴다. 아니면 그대로."""
    t = (text or "").strip()
    if not t:
        return t
    import re
    units = [u for u in re.split(r"(?<=[.?!])\s+|\s+", t) if u]
    norm = lambda u: re.sub(r"[\s.?!,\ufffd]", "", u)
    for size in range(1, len(units) - 1):
        head = units[:size]
        reps, i = 1, size
        while i + size <= len(units) and [norm(u) for u in units[i:i + size]] == [norm(u) for u in head]:
            reps, i = reps + 1, i + size
        rest, whole = "".join(norm(u) for u in units[i:]), "".join(norm(u) for u in head)
        cut = not rest or whole.startswith(rest)   # 뒤에 남은 것은 잘린 되풀이뿐
        # 두 번 넘게 되풀이 / 또는 한 덩어리 뒤에 그 앞부분(두 덩어리 이상)이 다시 나옴(「계산기 열어줘 계산기 열」)
        if cut and (reps >= 2 or ((head[-1][-1] in ".?!" or size >= 2) and len(units) - i >= 2)):
            return " ".join(head)
    return t


def find_hook(directory):
    for name in ("llm-cleanup.exe", "llm-cleanup.cmd", "llm-cleanup.bat", "llm-cleanup.ps1"):
        hook = Path(directory) / name
        if hook.is_file():
            return hook
    return None


def optional_hook(text, directory):
    """Windows counterpart of dictate.backend.optional_hook (same opt-in and fallback)."""
    hook = find_hook(directory)
    if not text or not os.environ.get("MURMUR_LLM_KEY") or hook is None:
        return text
    command = ([ "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(hook)]
               if hook.suffix == ".ps1" else [str(hook)])
    try:
        result = subprocess.run(command, input=text, capture_output=True, text=True, encoding="utf-8",
                                check=True, timeout=4, creationflags=subprocess.CREATE_NO_WINDOW)
        return result.stdout.strip() or text
    except (OSError, ValueError, subprocess.SubprocessError):
        log.warning("LLM hook unavailable; using local text")
        return text


class Pipeline:
    """Samples -> Murmur VAD gate -> Whisper (Murmur settings + hint preset + hints.txt)
    -> hallucination filter -> term corrections -> dictate.cleanup.clean -> optional hook."""

    def __init__(self, directory=None, engine=None, device="auto", preset=None):
        self.directory = Path(directory) if directory else paths.config_dir()
        if preset is None:
            from .settings import Settings
            preset = Settings(self.directory).get("hint_preset", "none")
        self.preset = preset
        self.engine = engine or Engine(device=device)

    def _lines(self, name):
        file = self.directory / name
        return file.read_text(encoding="utf-8-sig") if file.exists() else ""

    def hints(self):
        return build_prompt(self.preset, [line.strip() for line in self._lines("hints.txt").splitlines()])

    def run_audio(self, audio):
        started = time.perf_counter()
        windows = speech_windows(audio)
        raw, route = self.engine.transcribe(audio, self.hints(), windows)
        text = filter_transcript(raw, windows, parse_terms(self._lines("terms.txt")))
        text = optional_hook(clean(text), self.directory) if text else ""
        return dict(text=text, raw=raw, audio_s=round(len(audio) / SAMPLE_RATE, 3),
                    processing_ms=round((time.perf_counter() - started) * 1000, 1),
                    device=self.engine.device, route=route, speech_windows=windows)

    def run(self, path):
        return self.run_audio(read_wav(path))
