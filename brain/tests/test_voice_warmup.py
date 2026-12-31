"""모델을 올리는 중이면 「받아쓰기 준비 중」, 키를 뗀 뒤 시작 안 한 도중 받아쓰기는 하지 않는다."""
import asyncio

from test_speech_live import Voice, _control, _mac, _read_until, _send, run


def test_warming_shows_ready_text_and_skips_partials():
    v = Voice({"/p1.wav": "가", "/full.wav": "계산기 열어 줘"})
    state = {"ready": False}

    async def go(brain):
        brain.voice_ready = lambda: state["ready"]
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 700, "seq": 1},
                    {"type": "audio_partial", "path": "/p2.wav", "ms": 900, "seq": 2})
        h = await _read_until(mr, "hearing")
        await asyncio.sleep(0.2)
        seen = []
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1500, "partial_seq": 2, "tail_silent": True})
        await _read_until(mr, "status", keep=seen)
        while not any(m.get("state") == "listening" for m in seen):
            await _read_until(mr, "status", keep=seen)
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return h, seen, acc

    h, seen, acc = run(go, v)
    assert h["text"] == "받아쓰기 준비 중" and v.calls == ["/full.wav"]   # 도중 받아쓰기는 올리기 뒤에 줄 서지 않는다
    lt = [m["text"] for m in seen if m.get("state") == "listening"]
    assert lt and lt[0].startswith("받아쓰기 준비 중") and acc["text"] == "계산기 열어 줘"


def test_ready_shows_plain_status():
    v = Voice({"/full.wav": "메모장 켜"})

    async def go(brain):
        brain.voice_ready = lambda: True
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        seen = []
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 900})
        await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return brain

    run(go, v)
    assert v.calls == ["/full.wav"]


def test_release_drops_pending_partial_that_will_not_be_used():
    # 1을 받아쓰는 중에 2가 줄에 섰고, 2 뒤에 말을 더 하고 키를 뗐다: 2는 하지 않고 바로 전체를 받아쓴다.
    v = Voice({"/p1.wav": "크롬", "/p2.wav": "크롬 열고", "/full.wav": "크롬 열고 날씨 찾아 줘"}, delay=0.3)

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 600, "seq": 1})
        await asyncio.sleep(0.05)
        await _send(mw, {"type": "audio_partial", "path": "/p2.wav", "ms": 1200, "seq": 2},
                    {"type": "audio", "path": "/full.wav", "ms": 2400, "partial_seq": 2, "tail_silent": False})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    acc = run(go, v)
    assert acc["text"] == "크롬 열고 날씨 찾아 줘"   # 진짜 엔진은 잠금으로 차례를 지킨다
    assert v.calls == ["/p1.wav", "/full.wav"]   # 2는 하지 않았다


def test_release_keeps_pending_partial_when_it_is_the_reused_one():
    v = Voice({"/p1.wav": "크롬", "/p2.wav": "크롬 열어 줘"}, delay=0.3)

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 600, "seq": 1})
        await asyncio.sleep(0.05)
        await _send(mw, {"type": "audio_partial", "path": "/p2.wav", "ms": 1200, "seq": 2},
                    {"type": "audio", "path": "/full.wav", "ms": 1500, "partial_seq": 2, "tail_silent": True})
        acc = await _read_until(cr, "accepted")
        mw.close(); cw.close()
        return acc

    acc = run(go, v)
    assert acc["text"] == "크롬 열어 줘" and v.calls == ["/p1.wav", "/p2.wav"]
