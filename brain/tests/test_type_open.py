"""FIX_speechlive_1: 타이핑 칸(type_open·type_close)과 미리 만든 플래너 넘기기."""
import asyncio
import threading

from hejo.protocol import encode
from test_speech_live import L, MAC_CAPS, Planner, Voice, _control, _mac, _read_until, _send, run
from hejo.server import Brain


def test_caps_has_type_open_even_without_voice():
    async def go():
        brain = Brain(lambda **kw: None, L(), None)
        await brain.start()
        _, w, first = await _mac()
        w.close()
        await brain.close()
        return first
    assert asyncio.run(go())["caps"] == ["type_open"]


def test_type_open_then_text_hands_over_planner():
    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "frame", "seq": 3, "jpeg": ""}, {"type": "type_open"})
        await asyncio.sleep(0.1)
        await _send(mw, {"type": "text", "text": "계산기 열어 줘"})
        acc = await _read_until(cr, "accepted")
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        return acc

    acc = run(go, Voice({}))
    assert acc["text"] == "계산기 열어 줘"
    assert len(Planner.made) == 1 and Planner.made[0].calls[:1] == [("prefetch", 3)] and Planner.made[0].closed


def test_type_close_drops_planner_and_next_text_makes_new():
    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "type_open"})
        await asyncio.sleep(0.1)
        await _send(mw, {"type": "type_close"})
        await asyncio.sleep(0.1)
        await _send(mw, {"type": "text", "text": "메모 열어"})
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        return brain.speech

    assert run(go, Voice({})) is None
    assert len(Planner.made) == 2 and ("drop",) in Planner.made[0].calls and Planner.made[0].closed


def test_type_open_then_talk_reuses_planner():
    v = Voice({"/p1.wav": "말로 바꿈"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "type_open"})
        await asyncio.sleep(0.1)
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await _read_until(mr, "hearing")
        await _send(mw, {"type": "audio", "path": "/f.wav", "ms": 1100, "partial_seq": 1, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        return acc

    acc = run(go, v)
    assert acc["text"] == "말로 바꿈" and len(Planner.made) == 1
    assert ("prepare", "말로 바꿈") in Planner.made[0].calls


def test_type_open_while_working_does_not_prefetch():
    gate = threading.Event()

    class Slow(Planner):
        def plan(self, *a, **k):
            gate.wait(3)
            raise RuntimeError("x")

    async def go():
        Planner.made = []
        brain = Brain(Slow, L(), Voice({}))
        await brain.start()
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "frame", "seq": 1, "jpeg": ""}, {"type": "text", "text": "메모 열어"})
        await _read_until(cr, "accepted")
        await _send(mw, {"type": "type_open"})
        await asyncio.sleep(0.1)
        await _send(mw, {"type": "text", "text": "아니 노트로"})
        acc = await _read_until(cr, "accepted")
        gate.set()
        mw.close(); cw.close()
        await brain.close()
        return acc

    acc = asyncio.run(go())
    assert acc.get("steers") == ["아니 노트로"]
    assert not any(c[0] == "prefetch" for p in Planner.made for c in p.calls)


def test_locked_type_open_makes_nothing():
    async def go(brain):
        mr, mw, _ = await _mac()
        await _send(mw, {"type": "lock", "locked": True}, {"type": "type_open"})
        await asyncio.sleep(0.2)
        mw.close()
        return brain.speech

    assert run(go, Voice({})) is None and Planner.made == []


def test_old_app_text_without_type_open_unchanged():
    async def go(brain):
        mr, mw, _ = await _mac(caps=("front_title", "send_guard", "path", "talk_down", "box"))
        cr, cw = await _control()
        await _send(mw, {"type": "text", "text": "옛 앱 글"})
        acc = await _read_until(cr, "accepted")
        await _read_until(cr, "finish")
        mw.close(); cw.close()
        return acc

    assert run(go, Voice({}))["text"] == "옛 앱 글" and len(Planner.made) == 1 and Planner.made[0].calls == []
