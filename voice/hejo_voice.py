"""해조 음성: murdic(`dictate`)의 cohere2_ko를 한 번 올려 두고 되풀이해 쓴다.

표준 라이브러리만 쓴다(브레인은 Python 3.12, murdic 가상환경은 3.14 + MLX라 따로 돈다).
murdic 저장소·설정 파일은 읽기만 하고 고치지 않는다(--save-model을 주지 않는다).

    from hejo_voice import transcribe   # brain에서는 hejo.voice 로 다시 내보낸다
    transcribe("a.wav") -> {"text": str, "ms": float}

머딕이 모델을 같이 쓰게 켜 두었으면(settings.json "share_engine": true) 머딕 엔진의 소켓
(~/Library/Application Support/murdic/engine.sock)으로 먼저 받아쓴다. 소켓이 없거나, 모델이 다르거나,
답이 늦거나, 끊기면 자기 `dictate serve`를 그때 처음 띄운다. 소켓이 돌아오면 자기 프로세스를 닫는다.
키를 누를 때 talk_down() → 모델 깨우기(warm). 녹음 파일 경로만 보낸다. 소리·글은 기록하지 않는다.
"""
from __future__ import annotations

import atexit
import json
import os
import select
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

MODEL_ID = "cohere2_ko"
MURDIC_DIR = Path(os.environ.get("OSD_MURDIC_DIR", Path.home() / "murmur-dictate"))
MURDIC_PY = Path(os.environ.get("OSD_MURDIC_PYTHON", MURDIC_DIR / ".venv/bin/python"))
LOAD_TIMEOUT_S = 180.0
RUN_TIMEOUT_S = 60.0
SHARED_SOCK = Path(os.environ.get("OSD_MURDIC_SOCK", Path.home() / "Library/Application Support/murdic/engine.sock"))
SHARED_CONNECT_S = 1.0    # 연결·ping 답
SHARED_RUN_S = 25.0       # 받아쓰기 답. 넘으면 자기 프로세스로 되돌아간다
WARM_IDLE_S = 60.0        # 마지막 사용 뒤 이만큼 안 지났으면 깨우지 않는다
# 머딕 설정 폴더(dictate --config-dir). 앱 묶음은 머딕이 없는 맥에서 자기 폴더에 받은 모델을 쓴다(OSD_MURDIC_CONFIG).
MURDIC_CONFIG = os.environ.get("OSD_MURDIC_CONFIG")
MODEL_DIR = (Path(MURDIC_CONFIG) if MURDIC_CONFIG else Path.home() / "Library/Application Support/murdic") / "models/JUNGU--murdic-cohere-transcribe-2.0-ko-terms-8bit"


class VoiceError(RuntimeError):
    pass


def check_wav(path) -> dict:
    """WAV가 비어 있지 않은지 길이와 최댓값으로 먼저 본다. 16비트 PCM만 받는다."""
    try:
        with wave.open(str(path), "rb") as w:
            n, rate, width, ch = w.getnframes(), w.getframerate(), w.getsampwidth(), w.getnchannels()
            data = w.readframes(n)
    except (OSError, EOFError, wave.Error) as e:
        raise VoiceError(f"WAV를 읽지 못했다: {path}: {e}") from e
    if width != 2:
        raise VoiceError(f"16비트 WAV만 받는다(실제 {8 * width}비트): {path}")
    seconds = n / rate if rate else 0.0
    import array
    a = array.array("h")
    a.frombytes(data[: len(data) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    peak = max((abs(x) for x in a), default=0) / 32768
    if seconds < 0.2:
        raise VoiceError(f"음성이 너무 짧다({seconds:.2f}초): {path}")
    if peak < 0.005:
        raise VoiceError(f"음성이 무음이다(최댓값 {peak:.4f}): {path}")
    return {"seconds": seconds, "peak": peak, "rate": rate, "channels": ch}


class SharedEngine:
    """머딕 엔진 소켓의 손님. 요청마다 새로 연결한다(끊김이 다음 요청에 번지지 않게)."""

    def __init__(self, path=None, model_id: str = MODEL_ID):
        self.path = Path(path or SHARED_SOCK)
        self.model_id = model_id
        self._ids = iter(range(1, 1 << 62))

    def _ask(self, request: dict, timeout: float, conn: socket.socket | None = None) -> dict:
        own = conn is None
        if own:
            conn = self._connect()
        try:
            rid = next(self._ids)
            conn.settimeout(timeout)
            conn.sendall((json.dumps(dict(request, id=rid)) + "\n").encode("utf-8"))
            buf = b""
            end = time.monotonic() + timeout
            while True:
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        reply = json.loads(line)
                    except ValueError:
                        continue
                    if reply.get("id") == rid:
                        return reply
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError("shared engine timeout")
                conn.settimeout(left)
                chunk = conn.recv(65536)
                if not chunk:
                    raise ConnectionError("shared engine closed")
                buf += chunk
        finally:
            if own:
                conn.close()

    def _connect(self) -> socket.socket:
        if not self.path.exists():
            raise FileNotFoundError(str(self.path))
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(SHARED_CONNECT_S)
        try:
            conn.connect(str(self.path))
        except OSError:
            conn.close()
            raise
        return conn

    def usable(self) -> bool:
        """소켓이 살아 있고 같은 모델을 올려 두었는가."""
        try:
            pong = self._ask({"op": "ping"}, SHARED_CONNECT_S)
        except (OSError, TimeoutError, ValueError):
            return False
        return pong.get("event") == "pong" and pong.get("model") == self.model_id

    def transcribe(self, path) -> dict | None:
        """결과 dict. 쓸 수 없으면(없음·모델 다름·늦음·끊김) None — 이때 요청은 엔진에서 버려진다."""
        try:
            conn = self._connect()
        except OSError:
            return None
        try:
            pong = self._ask({"op": "ping"}, SHARED_CONNECT_S, conn)
            if pong.get("event") != "pong" or pong.get("model") != self.model_id:
                return None
            t0 = time.perf_counter()
            r = self._ask({"op": "transcribe", "wav": str(Path(path).resolve()), "model": self.model_id},
                          SHARED_RUN_S, conn)
        except (OSError, TimeoutError, ValueError):
            return None   # 연결을 닫으면 엔진은 아직 시작 안 한 요청을 버리고, 돌던 요청의 답은 버린다
        finally:
            conn.close()
        if r.get("event") == "result":
            return {"text": r.get("text", ""), "ms": round((time.perf_counter() - t0) * 1000, 1),
                    "model_ms": r.get("processing_ms"), "audio_s": r.get("audio_s"), "via": "shared"}
        if r.get("code") == "model_mismatch":
            return None
        raise VoiceError(r.get("message", "전사 오류"))   # 엔진이 이 파일을 읽고 실패했다: 다시 하지 않는다

    def warm(self) -> dict | None:
        try:
            return self._ask({"op": "warm"}, SHARED_RUN_S)
        except (OSError, TimeoutError, ValueError):
            return None


class Transcriber:
    """murdic `dictate serve` 프로세스 하나를 켜 두고 줄 단위 JSON으로 부른다."""

    def __init__(self, model_id: str = MODEL_ID):
        self.model_id = model_id
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.load_ms = 0.0
        self.stderr_tail: list[str] = []
        self.shared = SharedEngine(model_id=model_id)
        self.last_used = 0.0        # time.monotonic() of the last model run from this side
        self.via = ""               # "shared" | "own" (마지막 받아쓰기 길)

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        if not MURDIC_PY.exists():
            raise VoiceError(f"murdic 파이썬이 없다: {MURDIC_PY}")
        if not MODEL_DIR.is_dir():
            raise VoiceError(f"모델 폴더가 없다: {MODEL_DIR}")
        t0 = time.perf_counter()
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen(
            [str(MURDIC_PY), "-m", "dictate", "--model", self.model_id,
             *(["--config-dir", MURDIC_CONFIG] if MURDIC_CONFIG else []), "serve"],
            cwd=str(MURDIC_DIR), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1, env=env)
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        atexit.register(self.close)
        while True:
            ev = self._read(LOAD_TIMEOUT_S - (time.perf_counter() - t0))
            if ev.get("event") == "progress":
                continue
            if ev.get("event") == "ready":
                # ready 줄의 selected는 settings.json 값이라 로드된 모델이 아니다. 대신 모델 폴더를 미리 본다.
                self.load_ms = (time.perf_counter() - t0) * 1000
                self.ready_event = ev
                return
            if ev.get("event") == "model_error":
                self.close()
                raise VoiceError(f"모델을 올리지 못했다: {ev.get('message')}")

    def _drain_stderr(self):
        for line in self.proc.stderr:
            self.stderr_tail = (self.stderr_tail + [line.rstrip()])[-20:]

    def _read(self, timeout: float) -> dict:
        end = time.perf_counter() + timeout
        while True:
            left = end - time.perf_counter()
            if left <= 0:
                self.close()
                raise VoiceError("음성 서버 응답 시간 초과: " + " | ".join(self.stderr_tail[-3:]))
            r, _, _ = select.select([self.proc.stdout], [], [], min(left, 1.0))
            if r:
                line = self.proc.stdout.readline()
                if not line:
                    raise VoiceError("음성 서버가 끝났다: " + " | ".join(self.stderr_tail[-3:]))
                try:
                    return json.loads(line)
                except ValueError:
                    continue
            elif self.proc.poll() is not None:
                raise VoiceError("음성 서버가 끝났다: " + " | ".join(self.stderr_tail[-3:]))

    def transcribe(self, path) -> dict:
        check_wav(path)
        with self.lock:
            r = self.shared.transcribe(path)
            if r is not None:
                self.via = "shared"
                self.last_used = time.monotonic()
                self._release_own()
                return r
            self.via = "own"
            self.start()
            t0 = time.perf_counter()
            self.proc.stdin.write(json.dumps({"wav": str(Path(path).resolve())}) + "\n")
            self.proc.stdin.flush()
            while True:
                ev = self._read(RUN_TIMEOUT_S)
                if ev.get("event") == "result":
                    self.last_used = time.monotonic()
                    return {"text": ev.get("text", ""), "ms": round((time.perf_counter() - t0) * 1000, 1),
                            "model_ms": ev.get("processing_ms"), "audio_s": ev.get("audio_s"), "via": "own"}
                if ev.get("event") == "error":
                    raise VoiceError(ev.get("message", "전사 오류"))

    def warm(self) -> str:
        """키를 누를 때. 기다리지 않게 따로 부른다. 돌려주는 값은 시험·기록용 한 낱말."""
        if time.monotonic() - self.last_used < WARM_IDLE_S:
            return "recent"
        r = self.shared.warm()
        if r is not None:
            if self.lock.acquire(blocking=False):   # 받아쓰는 중이면 닫지 않는다(다음 받아쓰기 때 닫힌다)
                try:
                    self._release_own()
                finally:
                    self.lock.release()
            return "shared-skipped" if r.get("skipped") else "shared"
        # 소켓이 없다. 자기 프로세스가 이미 떠 있을 때만 깨운다(여기서 새로 올리지 않는다).
        if not self.lock.acquire(blocking=False):
            return "busy"
        try:
            if not (self.proc and self.proc.poll() is None):
                return "none"
            self.proc.stdin.write(json.dumps({"op": "warm"}) + "\n")
            self.proc.stdin.flush()
            self._read(RUN_TIMEOUT_S)   # warmed, 또는 옛 엔진의 error 한 줄
            self.last_used = time.monotonic()
            return "own"
        except (OSError, VoiceError):
            return "failed"
        finally:
            self.lock.release()

    def _release_own(self):
        """머딕 소켓을 쓸 수 있으면 자기 프로세스를 닫아 메모리를 돌려준다. lock 을 쥔 채 부른다."""
        if self.proc and self.proc.poll() is None:
            print(json.dumps({"voice": "shared engine back, closing own"}), file=sys.stderr, flush=True)
            self.close()

    def close(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(timeout=5)
            except Exception:
                p.kill()
        if p:
            for f in (p.stdout,):
                try:
                    f.close()
                except Exception:
                    pass


_default: Transcriber | None = None


def _get() -> Transcriber:
    global _default
    if _default is None:
        _default = Transcriber()
    return _default


def transcribe(path) -> dict:
    """{text, ms}. 머딕 소켓이 되면 그것으로, 아니면 첫 호출에서 자기 모델을 올린다."""
    r = _get().transcribe(path)
    return {"text": r["text"], "ms": r["ms"]}


def warmup() -> float:
    """자기 프로세스를 지금 올린다(시험용). 브레인은 probe() 를 쓴다."""
    _get().start()
    return _get().load_ms


def probe() -> str:
    """브레인을 켤 때. 모델을 올리지 않는다. "shared" 면 머딕 엔진을 쓴다, "own" 이면 처음 받아쓸 때 올린다."""
    return "shared" if _get().shared.usable() else "own"


def talk_down() -> str:
    """말하기 키를 누른 순간. 모델 깨우기를 보낸다. 몇 초 걸릴 수 있으니 따로 도는 스레드에서 부른다."""
    return _get().warm()


def close():
    if _default:
        _default.close()
