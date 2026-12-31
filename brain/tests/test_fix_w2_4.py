"""FIX_W2_4: actions 의 frame_seq, 계획 뒤 크기·모니터 바뀜 → 다시 계획, 앱의 display switched → 다시 계획."""
import asyncio
import json
import os
from pathlib import Path

from hejo.protocol import sock_path
from test_loop import ScriptPlanner, click, control_task, finish_of, setup


def _events(tid):
    return [json.loads(l) for l in
            (Path(os.environ["HEJO_RUNS"]) / tid / "events.jsonl").read_text().splitlines()]


def _summary(tid):
    return json.loads((Path(os.environ["HEJO_RUNS"]) / tid / "summary.json").read_text())


def _run(batches, holder=None, **kw):
    async def go():
        p = ScriptPlanner(batches)
        brain, mac = await setup(p, **kw)
        if holder is not None:
            holder["mac"] = mac
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return finish_of(got), mac, p
    return asyncio.run(go())


def test_frame_seq_is_the_planned_frame_including_auto_ink():
    f, mac, p = _run([[click("5")], [click("+")], [{"op": "stop", "ok": True, "answer": "5"}]])
    plans = [e for e in _events(f["task_id"]) if e["type"] == "plan"]
    msgs = mac.action_msgs
    assert f["ok"] and len(msgs) == 3            # 클릭 둘 + 브레인이 더한 ink
    assert [m["frame_seq"] for m in msgs[:2]] == [plans[0]["frame_seq"], plans[1]["frame_seq"]]
    assert msgs[2]["items"][0]["op"] == "ink" and msgs[2]["frame_seq"] == plans[2]["frame_seq"]
    # 플래너가 받은 그림 파일 = 그 seq 의 프레임
    assert all(Path(s[1]).name == f"{pl['frame_seq']:05d}.jpg" for s, pl in zip(p.seen, plans))


def test_size_change_after_plan_discards_and_replans():
    holder = {}

    def first(n):
        holder["mac"].size = (1056, 594)        # 계획하는 동안 다른 모니터로 바뀜
        return [{"op": "text", "text": "a"}, click("5")]   # 첫 동작이 click 이 아니어도 잡는다

    f, mac, p = _run([first, [{"op": "stop", "ok": True, "answer": "ok"}]], holder=holder, size=(1056, 687))
    ev = _events(f["task_id"])
    plans = [e for e in ev if e["type"] == "plan"]
    disc = [e for e in ev if e["type"] == "discard"]
    assert f["ok"] and p.calls == 2
    assert not [m for m in mac.action_msgs if any(i["op"] in ("click", "text") for i in m["items"])]
    assert disc and disc[0]["why"] == "frame size changed"
    assert disc[0]["frame_wh"] == [1056, 687] and disc[0]["fresh_wh"] == [1056, 594]
    second = next(e for e in ev if e["type"] == "frame" and e["seq"] == plans[1]["frame_seq"])
    assert (second["w"], second["h"]) == (1056, 594)
    assert _summary(f["task_id"])["discarded"] == 1


def test_display_switched_error_replans_not_fails():
    err = "display switched: capture a new frame and plan again"
    f, mac, p = _run([[click("5")], [click("5")], [{"op": "stop", "ok": True, "answer": "5"}]],
                     fail_coord_once=err)
    ev = _events(f["task_id"])
    assert f["ok"] and p.calls == 3 and mac.display == "5"
    assert [e for e in ev if e["type"] == "replan"][0]["error"] == err
    assert _summary(f["task_id"])["replans"] == 1


def test_unknown_frame_seq_error_replans():
    f, mac, p = _run([[click("7")], [click("7")], [{"op": "stop", "ok": True, "answer": "7"}]],
                     fail_coord_once="frame_seq 3 의 geometry 없음")
    assert f["ok"] and p.calls == 3 and _summary(f["task_id"])["replans"] == 1


def test_replan_still_bounded_by_limits():
    from hejo.server import Limits
    async def go():
        p = ScriptPlanner([[click("1")]])
        brain, mac = await setup(p, Limits(max_calls=3, repeat_stop=99, frame_wait=1, result_wait=2))
        async def keep_failing():
            while True:
                mac.fail_coord_once = "display switched: capture a new frame and plan again"
                await asyncio.sleep(0.01)
        t = asyncio.create_task(keep_failing())
        got = await control_task({"type": "task", "text": "x"})
        t.cancel()
        await mac.close(); await brain.close()
        return finish_of(got), p
    f, p = asyncio.run(go())
    assert f["error"] == "limit: model calls" and p.calls == 3
