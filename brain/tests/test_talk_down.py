"""voice-share: 말하기 키 누름(talk_down) → 모델 깨우기. 녹음·받아쓰기는 깨우기를 기다리지 않는다."""
import asyncio
import threading
import time

from hejo.protocol import decode, encode, sock_path
from hejo.server import Brain, Limits


def L():
    return Limits(frame_wait=1, result_wait=2, confirm_wait=0.5, settle_delay=0.05, settle_max=0.4)


async def _mac(caps=("front_title", "send_guard", "path", "talk_down")):
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "mac", "v": 1, "caps": list(caps)}))
    await w.drain()
    first = decode(await asyncio.wait_for(r.readline(), 2))
    return r, w, first


def test_caps_and_talk_down_does_not_block_audio():
    calls = []

    def slow_warm():
        calls.append(("warm-start", time.monotonic(), threading.current_thread() is threading.main_thread()))
        time.sleep(1.0)
        calls.append(("warm-end", time.monotonic(), False))
        return "shared"

    def transcribe(path):
        calls.append(("transcribe", time.monotonic(), False))
        raise RuntimeError("stop here")   # 작업은 voice 오류로 끝난다(플래너를 부르지 않는다)

    async def go():
        brain = Brain(lambda os_name="mac": None, L(), transcribe)
        brain.talk_down = slow_warm
        await brain.start()
        r, w, first = await _mac()
        t0 = time.monotonic()
        w.write(encode({"type": "talk_down"}))
        w.write(encode({"type": "audio", "path": "/tmp/none.wav", "ms": 900}))
        await w.drain()
        for _ in range(100):
            if any(c[0] == "transcribe" for c in calls):
                break
            await asyncio.sleep(0.02)
        took = time.monotonic() - t0
        await asyncio.sleep(1.1)
        w.close()
        await brain.close()
        return first, took, t0

    first, took, t0 = asyncio.run(go())
    assert first["type"] == "status" and first["caps"] == ["talk_down", "audio_partial", "type_open"]   # 받아쓰기가 있으면 audio_partial 도 알린다
    names = [c[0] for c in calls]
    assert names[:1] == ["warm-start"] and "transcribe" in names and "warm-end" in names
    tr = next(c[1] for c in calls if c[0] == "transcribe")
    assert tr - t0 < 0.5 and took < 0.5                    # 받아쓰기가 깨우기(1초)를 기다리지 않았다
    assert not calls[0][2]                                 # 깨우기는 이벤트 루프 밖 스레드에서 돈다


def test_without_talk_down_no_caps_and_message_ignored():
    async def go():
        brain = Brain(lambda os_name="mac": None, L(), None)
        await brain.start()
        r, w, first = await _mac(caps=("front_title",))
        w.write(encode({"type": "talk_down"}))           # 옛 앱/옛 브레인 조합: 아무 일도 없다
        w.write(encode({"type": "lock", "locked": False}))
        await w.drain()
        await asyncio.sleep(0.1)
        alive = brain.mac is not None
        w.close()
        await brain.close()
        return first, alive

    first, alive = asyncio.run(go())
    assert first.get("caps") == ["type_open"] and alive   # 받아쓰기 없는 브레인은 type_open 만


def test_talk_down_failure_is_swallowed():
    def broken():
        raise OSError("socket gone")

    async def go():
        brain = Brain(lambda os_name="mac": None, L(), None)
        brain.talk_down = broken
        await brain.start()
        r, w, _ = await _mac()
        for _ in range(3):
            w.write(encode({"type": "talk_down"}))
        await w.drain()
        await asyncio.sleep(0.2)
        alive = brain.mac is not None
        w.close()
        await brain.close()
        return alive

    assert asyncio.run(go())
