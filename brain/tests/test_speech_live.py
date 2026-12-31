"""TASK_speechlive: 말하는 도중 미리 받아쓰기(audio_partial)와 플래너 미리 알리기. LIVE_CONTRACT 참고."""
import asyncio
import threading
import time

from hejo.protocol import decode, encode, sock_path
from hejo.server import Brain, Limits

MAC_CAPS = ("front_title", "send_guard", "path", "talk_down", "box", "audio_partial")


def L():
    return Limits(frame_wait=0.3, result_wait=1, confirm_wait=0.3, settle_delay=0.05, settle_max=0.2)


class Planner:
    made = []

    def __init__(self, **kw):
        self.kw, self.calls, self.closed = kw, [], False
        Planner.made.append(self)

    def prefetch(self, frame):
        self.calls.append(("prefetch", (frame or {}).get("seq")))

    def prepare(self, text, frame):
        self.calls.append(("prepare", text))

    def drop_prepared(self):
        self.calls.append(("drop",))

    def plan(self, *a, **k):
        raise RuntimeError("시험: 여기까지")

    def close(self):
        self.closed = True


class Voice:
    """경로별 글과 걸리는 시간. 부른 차례를 남긴다. 동시에 둘이 돌면 적어 둔다."""

    def __init__(self, texts, delay=0.15, fail=()):
        self.texts, self.delay, self.fail = texts, delay, set(fail)
        self.calls, self.running, self.overlap = [], 0, 0
        self.lock = threading.Lock()

    def __call__(self, path):
        with self.lock:
            self.running += 1
            self.overlap = max(self.overlap, self.running)
            self.calls.append(path)
        try:
            time.sleep(self.delay)
            if path in self.fail:
                raise RuntimeError("받아쓰기 실패")
            return {"text": self.texts.get(path, ""), "ms": int(self.delay * 1000)}
        finally:
            with self.lock:
                self.running -= 1


async def _mac(caps=MAC_CAPS):
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "mac", "v": 1, "caps": list(caps)}))
    await w.drain()
    first = decode(await asyncio.wait_for(r.readline(), 2))
    return r, w, first


async def _control():
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "control", "v": 1}))
    await w.drain()
    await asyncio.sleep(0.05)   # 브레인이 control 을 받아 둔 뒤에 앱 메시지를 보낸다
    return r, w


async def _read_until(r, typ, timeout=3.0, keep=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        line = await asyncio.wait_for(r.readline(), end - time.monotonic())
        m = decode(line) if line else None
        if m is None:
            continue
        if keep is not None:
            keep.append(m)
        if m.get("type") == typ:
            return m
    raise AssertionError(f"{typ} 안 옴")


async def _send(w, *msgs):
    for m in msgs:
        w.write(encode(m))
    await w.drain()


def run(coro_fn, voice, planner=True):
    Planner.made = []

    async def go():
        brain = Brain(Planner if planner else (lambda **kw: None), L(), voice)
        brain.talk_down = lambda: "warm"
        await brain.start()
        try:
            return await coro_fn(brain)
        finally:
            await brain.close()
    return asyncio.run(go())


def test_caps_include_audio_partial_only_with_voice():
    async def a(brain):
        _, w, first = await _mac()
        w.close()
        return first
    assert run(a, Voice({}))["caps"] == ["talk_down", "audio_partial", "type_open"]

    async def b():
        brain = Brain(lambda **kw: None, L(), None)
        await brain.start()
        _, w, first = await _mac()
        w.close()
        await brain.close()
        return first
    assert asyncio.run(b())["caps"] == ["type_open"]   # 받아쓰기가 없는 브레인(--no-voice)은 audio_partial 을 알리지 않는다


def test_same_text_is_reused_and_planner_is_handed_over():
    v = Voice({"/p1.wav": "크롬 열어 줘", "/full.wav": "다르게 들린 글"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "frame", "seq": 7, "jpeg": ""}, {"type": "talk_down"},
                    {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        hearing = await _read_until(mr, "hearing")
        await asyncio.sleep(0.05)
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1300, "partial_seq": 1, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        return hearing, acc

    hearing, acc = run(go, v)
    assert hearing["text"] == "크롬 열어 줘" and hearing["seq"] == 1
    assert acc["text"] == "크롬 열어 줘" and v.calls == ["/p1.wav"]       # 전체를 다시 받아쓰지 않았다
    assert len(Planner.made) == 1                                         # 누를 때 만든 플래너를 작업이 받았다
    p = Planner.made[0]
    assert p.calls[:2] == [("prefetch", 7), ("prepare", "크롬 열어 줘")] and p.closed


def test_reuse_waits_for_running_partial():
    v = Voice({"/p1.wav": "메모 앱 열어"}, delay=0.4)

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 800, "seq": 1})
        await asyncio.sleep(0.1)   # 아직 받아쓰는 중에 키를 뗀다
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1100, "partial_seq": 1, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    assert run(go, v)["text"] == "메모 앱 열어" and v.calls == ["/p1.wav"]


def test_speech_after_partial_means_fresh_transcription():
    v = Voice({"/p1.wav": "크롬 열고", "/full.wav": "크롬 열고 날씨 찾아 줘"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 700, "seq": 1})
        await _read_until(mr, "hearing")
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 2000, "partial_seq": 1, "tail_silent": False})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    acc = run(go, v)
    assert acc["text"] == "크롬 열고 날씨 찾아 줘" and v.calls == ["/p1.wav", "/full.wav"]
    assert len(Planner.made) == 1 and ("prepare", "크롬 열고") in Planner.made[0].calls   # 플래너는 같은 것, 글은 최종


def test_only_newest_partial_runs_and_old_order_is_ignored():
    v = Voice({f"/p{i}.wav": f"글{i}" for i in range(1, 6)}, delay=0.3)

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 500, "seq": 1})
        await asyncio.sleep(0.05)
        await _send(mw, {"type": "audio_partial", "path": "/p2.wav", "ms": 900, "seq": 2},
                    {"type": "audio_partial", "path": "/p3.wav", "ms": 1300, "seq": 3},
                    {"type": "audio_partial", "path": "/p2.wav", "ms": 900, "seq": 2})   # 늦게 온 옛 것
        seen = []
        await _read_until(mr, "hearing", keep=seen)
        h = await _read_until(mr, "hearing", keep=seen) if seen[-1]["seq"] != 3 else seen[-1]
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1600, "partial_seq": 3, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return seen, h, acc

    seen, h, acc = run(go, v)
    assert v.calls == ["/p1.wav", "/p3.wav"] and v.overlap == 1   # 2는 건너뛰고, 줄 세우지 않고, 겹치지 않았다
    assert [m["seq"] for m in seen if m["type"] == "hearing"] == [3]   # 1은 끝났을 때 이미 옛것: 보이지 않는다
    assert h["text"] == "글3" and acc["text"] == "글3"


def test_partial_seq_mismatch_or_missing_is_fresh():
    v = Voice({"/p1.wav": "가", "/full.wav": "가나다"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 500, "seq": 1})
        await _read_until(mr, "hearing")
        # 앱은 2를 보냈다고 하지만 브레인은 못 받았다(파일 쓰기 실패 등)
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 900, "partial_seq": 2, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    assert run(go, v)["text"] == "가나다" and v.calls == ["/p1.wav", "/full.wav"]


def test_old_app_and_old_brain_paths():
    # 옛 앱: audio_partial 을 모르고 audio 에 partial_seq 가 없다. 미리 만든 플래너 없음, 전과 같이 받아쓴다.
    v = Voice({"/full.wav": "옛 앱"})

    async def go(brain):
        mr, mw, _ = await _mac(caps=("front_title", "send_guard", "path", "talk_down", "box"))
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio", "path": "/full.wav", "ms": 900})
        acc = await _read_until(cr, "accepted")
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        return acc

    acc = run(go, v)
    assert acc["text"] == "옛 앱" and v.calls == ["/full.wav"]
    assert len(Planner.made) == 1 and Planner.made[0].calls == []   # 작업이 만든 것 하나, prefetch 없음
    # 옛 플래너(prefetch·prepare 없음)도 미리 만들어 넘긴다
    v2 = Voice({"/p1.wav": "옛 플래너"})

    class Old:
        made = 0

        def __init__(self, **kw):
            Old.made += 1

        def plan(self, *a, **k):
            raise RuntimeError("x")

    async def go2():
        brain = Brain(Old, L(), v2)
        await brain.start()
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await _read_until(mr, "hearing")
        await _send(mw, {"type": "audio", "path": "/f.wav", "ms": 1200, "partial_seq": 1, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        await brain.close()
        return acc
    assert asyncio.run(go2())["text"] == "옛 플래너" and Old.made == 1


def test_dropped_recording_drops_prepared_planner():
    v = Voice({"/p1.wav": "지워 줘"})

    async def go(brain):
        mr, mw, _ = await _mac()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await _read_until(mr, "hearing")
        await asyncio.sleep(0.05)
        await _send(mw, {"type": "talk_drop"})
        await asyncio.sleep(0.2)
        # 다음 누름이 앞 누름 없이(audio 없이) 오면 앞 것을 버린다
        await _send(mw, {"type": "talk_down"})
        await asyncio.sleep(0.2)
        await _send(mw, {"type": "talk_down"})
        await asyncio.sleep(0.2)
        mw.close()
        return brain.task

    assert run(go, v) is None                                     # 작업은 시작하지 않았다
    assert len(Planner.made) == 3 and all(p.closed for p in Planner.made[:2])
    assert ("drop",) in Planner.made[0].calls and Planner.made[0].calls.index(("drop",)) > 0


def test_partial_transcribe_error_falls_back_to_full():
    v = Voice({"/full.wav": "전체 글"}, fail={"/p1.wav"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await asyncio.sleep(0.3)
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1000, "partial_seq": 1, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    assert run(go, v)["text"] == "전체 글" and v.calls == ["/p1.wav", "/full.wav"]


def test_empty_partial_text_falls_back_to_full():
    v = Voice({"/p1.wav": "", "/full.wav": "끝까지 들은 글"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await asyncio.sleep(0.3)
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1000, "partial_seq": 1, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    assert run(go, v)["text"] == "끝까지 들은 글"


def test_lock_drops_speech_and_ignores_partials():
    v = Voice({"/p1.wav": "잠김"})

    async def go(brain):
        mr, mw, _ = await _mac()
        await _send(mw, {"type": "talk_down"}, {"type": "lock", "locked": True},
                    {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await asyncio.sleep(0.3)
        mw.close()
        return brain.speech

    assert run(go, v) is None and v.calls == []
    assert all(p.closed for p in Planner.made)


def test_steering_prefetches_transcript_only():
    """하던 일이 있을 때 누르면(도중에 바로잡기) 받아쓰기만 미리 하고 플래너에는 알리지 않는다."""
    v = Voice({"/p1.wav": "아니 메모 말고 노트", "/full.wav": "x"})
    gate = threading.Event()

    class Slow(Planner):
        def plan(self, *a, **k):
            gate.wait(3)
            raise RuntimeError("x")

    async def go():
        Planner.made = []
        brain = Brain(Slow, L(), v)
        await brain.start()
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "frame", "seq": 1, "jpeg": ""}, {"type": "text", "text": "메모 열어"})
        await _read_until(cr, "accepted")
        n_before = len(Planner.made)
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await _read_until(mr, "hearing")
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1100, "partial_seq": 1, "tail_silent": True})
        msgs = []
        acc = await _read_until(cr, "accepted", keep=msgs)
        gate.set()
        mw.close(); cw.close()
        await brain.close()
        return n_before, acc

    n_before, acc = asyncio.run(go())
    assert acc.get("steers") == ["아니 메모 말고 노트"] and v.calls == ["/p1.wav"]
    first = Planner.made[0]
    assert n_before == 1 and not any(c[0] in ("prefetch", "prepare") for p in Planner.made for c in p.calls)
    assert first.closed
