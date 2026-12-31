import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from fakemac import FakeMac
from hejo.planner import Step
from hejo.protocol import encode, decode, sock_path
from hejo.server import Brain, Limits


class ScriptPlanner:
    """정해 둔 묶음을 차례로 낸다. 끝나면 마지막 묶음을 되풀이한다."""

    def __init__(self, batches, labels=None, delay=0.0):
        self.batches, self.labels, self.delay, self.calls = batches, labels or {}, delay, 0
        self.seen = []

    def plan(self, text, frame_path, w, h, history):
        if self.delay:
            time.sleep(self.delay)
        self.seen.append((text, frame_path, len(history)))
        b = self.batches[min(self.calls, len(self.batches) - 1)]
        self.calls += 1
        if callable(b):
            b = b(self.calls)
        labels = [self.labels.get(i.get("op") + str(i.get("x", "")), "") for i in b]
        return list(b), labels, "", {"input": 4600, "cached": 0, "output": 20}, 5


KEYS = json.loads((Path(__file__).parent / "fixtures/calc_keys.json").read_text())


def click(k):
    x, y = KEYS[k]
    return {"op": "click", "x": x, "y": y, "button": "left", "count": 1}


async def setup(planner, limits=None, transcribe=None, **mac_kw):
    brain = Brain(lambda: planner, limits or Limits(frame_wait=2, result_wait=3, confirm_wait=0.5),
                  transcribe)
    await brain.start()
    mac = FakeMac(sock_path(), **mac_kw)
    await mac.connect()
    await asyncio.sleep(0.05)
    return brain, mac


async def control_task(msg, stop_after=None, timeout=10):
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "control", "v": 1}))
    w.write(encode(msg))
    await w.drain()
    got = []
    end = time.monotonic() + timeout
    sent_stop = False
    while time.monotonic() < end:
        if stop_after is not None and not sent_stop and any(m["type"] == "accepted" for m in got):
            await asyncio.sleep(stop_after)
            w.write(encode({"type": "stop"}))
            await w.drain()
            sent_stop = True
        try:
            line = await asyncio.wait_for(r.readline(), 0.2)
        except asyncio.TimeoutError:
            continue
        m = decode(line)
        if m:
            got.append(m)
            if m["type"] == "finish":
                break
    w.close()
    return got


def finish_of(got):
    return next(m for m in got if m["type"] == "finish")


def run(coro):
    return asyncio.run(coro)


def test_calc_5_plus_5_end_to_end():
    async def go():
        p = ScriptPlanner([[click("5"), click("+"), click("5"), click("=")],
                           [{"op": "ink", "text": "10", "x": 600, "y": 100},
                            {"op": "stop", "ok": True, "answer": "10"}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "5 더하기 5"})
        await mac.close(); await brain.close()
        return got, mac, p

    got, mac, p = run(go())
    f = finish_of(got)
    assert f["ok"] and f["answer"] == "10", f
    assert mac.display == "10"
    assert got[0]["type"] == "accepted" and got[0]["text"] == "5 더하기 5"
    tid = f["task_id"]
    d = Path(os.environ["HEJO_RUNS"]) / tid
    summ = json.loads((d / "summary.json").read_text())
    for k in ["task_id", "text", "source", "stt_ms", "t_start", "t_end", "ok", "answer", "actions",
              "model_calls", "tokens"]:
        assert k in summ
    assert summ["actions"] == 5 and summ["model_calls"] == 2 and summ["tokens"] == 2 * 4620
    ev = [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines()]
    acts = [e for e in ev if e["type"] == "actions"]
    res = [e for e in ev if e["type"] == "result"]
    ids = {it["id"] for a in acts for it in a["items"]}
    assert ids and ids == {r["id"] for r in res}
    assert all("op" in it for a in acts for it in a["items"])
    assert all("t_start" in r and "t_end" in r for r in res)
    assert not any("jpeg_b64" in e for e in ev)
    frames = [e for e in ev if e["type"] == "frame"]
    assert frames and all(Path(e["jpeg_path"]).exists() for e in frames)
    assert p.seen[1][2] == 1  # 두 번째 호출은 지난 묶음 1개를 받는다
    assert oct(os.stat(sock_path()).st_mode & 0o777) if sock_path().exists() else True


def test_socket_mode_0600():
    async def go():
        brain = Brain(lambda: None)
        await brain.start()
        mode = os.stat(sock_path()).st_mode & 0o777
        await brain.close()
        return mode
    assert run(go()) == 0o600


def test_action_limit():
    async def go():
        p = ScriptPlanner([lambda n: [click(str(n % 10))] * 6])
        brain, mac = await setup(p, Limits(max_actions=13, frame_wait=1, result_wait=2))
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["error"] == "limit: actions"
    assert len(mac.executed) == 13


def test_model_call_limit():
    async def go():
        p = ScriptPlanner([lambda n: [{"op": "inspect"}] if n % 2 else [click("1")]])
        brain, mac = await setup(p, Limits(max_calls=4, frame_wait=1, result_wait=2))
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, p
    got, p = run(go())
    assert finish_of(got)["error"] == "limit: model calls" and p.calls == 4


def test_time_limit():
    async def go():
        p = ScriptPlanner([lambda n: [click(str(n % 10))]], delay=0.3)
        brain, mac = await setup(p, Limits(max_seconds=1.0, frame_wait=1, result_wait=2))
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got
    assert finish_of(run(go()))["error"] == "limit: time"


def test_repeat_on_unchanged_screen_stops():
    async def go():
        p = ScriptPlanner([[{"op": "click", "x": 50, "y": 300, "button": "left", "count": 1}]])
        brain, mac = await setup(p, static=True)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, p
    got, p = run(go())
    assert finish_of(got)["error"].startswith("repeat") and p.calls == 3


def test_same_actions_but_screen_changes_is_not_repeat():
    async def go():
        # 같은 '1' 클릭이지만 화면 숫자가 바뀐다 → 되풀이로 보지 않는다.
        p = ScriptPlanner([[click("1")], [click("1")], [click("1")],
                           [{"op": "stop", "ok": True, "answer": "111"}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got
    assert finish_of(run(go()))["ok"]


@pytest.mark.parametrize("policy,expect_ok,expect_exec", [("allow", True, 2), ("deny", False, 1),
                                                          ("silent", False, 1)])
def test_confirm_gate(policy, expect_ok, expect_exec):
    async def go():
        p = ScriptPlanner([[click("5"), {"op": "click", "x": 700, "y": 30, "button": "left", "count": 1},
                            {"op": "stop", "ok": True, "answer": "sent"}]],
                          labels={"click700": "Send button"})
        brain, mac = await setup(p, confirm=policy)
        got = await control_task({"type": "task", "text": "보내"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert f["ok"] is expect_ok
    assert len(mac.confirms) == 1 and "보내기" in mac.confirms[0]["text"]
    # 확인 전 '5' 클릭만, 허락하면 Send 까지(성공하면 브레인이 붙인 답 ink 는 따로 센다)
    assert len([i for i in mac.executed if i["op"] != "ink"]) == expect_exec
    if not expect_ok:
        assert f["error"] == ("confirm timeout: send" if policy == "silent" else "confirm denied: send")


def test_stop_from_control_is_fast():
    async def go():
        p = ScriptPlanner([lambda n: [click("1")] * 3], delay=0.05)
        brain, mac = await setup(p, action_delay=0.05)
        t0 = time.monotonic()
        got = await control_task({"type": "task", "text": "x"}, stop_after=0.3)
        dt = time.monotonic() - t0
        await mac.close(); await brain.close()
        return got, dt
    got, dt = run(go())
    assert finish_of(got)["error"] == "stopped by control" and dt < 1.5


def test_stop_key_from_mac():
    async def go():
        p = ScriptPlanner([lambda n: [click("2")]], delay=0.05)
        brain, mac = await setup(p)
        ctl = asyncio.create_task(control_task({"type": "task", "text": "x"}))
        await asyncio.sleep(0.4)
        await mac.stop_key()
        got = await ctl
        await mac.close(); await brain.close()
        return got
    assert finish_of(run(go()))["error"] == "stopped by user"


def test_audio_task_uses_transcribe():
    calls = []

    def fake_tr(path):
        calls.append(path)
        return {"text": "계산기 열어", "ms": 321}

    async def go():
        p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": "done"}]])
        brain, mac = await setup(p, transcribe=fake_tr)
        got = await control_task({"type": "task", "audio_path": "/x.wav"})
        await mac.close(); await brain.close()
        return got, p
    got, p = run(go())
    f = finish_of(got)
    assert f["ok"] and calls == ["/x.wav"] and p.seen[0][0] == "계산기 열어"
    acc = next(m for m in got if m["type"] == "accepted")
    assert acc["text"] == "계산기 열어"
    summ = json.loads((Path(os.environ["HEJO_RUNS"]) / f["task_id"] / "summary.json").read_text())
    assert summ["source"] == "audio" and summ["stt_ms"] == 321


def test_voice_error_goes_to_finish():
    class VoiceError(RuntimeError):
        pass

    def bad(path):
        raise VoiceError("silent audio")

    async def go():
        brain, mac = await setup(ScriptPlanner([[]]), transcribe=bad)
        got = await control_task({"type": "task", "audio_path": "/x.wav"})
        await mac.close(); await brain.close()
        return got
    f = finish_of(run(go()))
    assert not f["ok"] and "silent audio" in f["error"]


def test_mac_audio_message_starts_task():
    async def go():
        p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": "ok"}]])
        brain, mac = await setup(p, transcribe=lambda path: {"text": "hi", "ms": 5})
        await mac.send({"type": "audio", "path": "/a.wav", "ms": 900})
        for _ in range(50):
            if mac.finishes:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.1)
        await mac.close(); await brain.close()
        return mac
    mac = run(go())
    assert mac.finishes and mac.finishes[0]["ok"]
    assert "listening" in mac.statuses and "thinking" in mac.statuses and mac.statuses[-1] == "idle"


def test_no_mac_fails():
    async def go():
        brain = Brain(lambda: ScriptPlanner([[]]))
        await brain.start()
        got = await control_task({"type": "task", "text": "x"})
        await brain.close()
        return got
    f = finish_of(run(go()))
    assert not f["ok"] and "not connected" in f["error"]


def test_failed_action_is_reported_to_planner():
    async def go():
        p = ScriptPlanner([[{"op": "text", "text": "abc"}, click("1")],
                           [{"op": "stop", "ok": False, "answer": "cannot type"}]])
        brain, mac = await setup(p, fail_ops={"text"})
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, mac, p, brain
    got, mac, p, brain = run(go())
    f = finish_of(got)
    assert not f["ok"] and mac.executed == [] and p.seen[1][2] == 1


def test_busy_rejects_second_task():
    async def go():
        p = ScriptPlanner([lambda n: [click("1")]], delay=0.2)
        brain, mac = await setup(p)
        t1 = asyncio.create_task(control_task({"type": "task", "text": "a"}, stop_after=0.6))
        await asyncio.sleep(0.2)
        got2 = await control_task({"type": "task", "text": "b"}, timeout=2)
        await t1
        await mac.close(); await brain.close()
        return got2
    f = finish_of(run(go()))
    assert f["error"] == "busy"


def test_bad_hello_is_dropped():
    async def go():
        brain = Brain(lambda: None)
        await brain.start()
        r, w = await asyncio.open_unix_connection(str(sock_path()))
        w.write(b'{"type":"task","text":"x"}\n')
        await w.drain()
        line = await asyncio.wait_for(r.readline(), 2)
        await brain.close()
        return line
    assert run(go()) == b""
