"""FIX_W2_1: 이미 화면에 있던 결과를 쓰지 않게 하는 지시 + 브레인이 답 손글씨를 보장."""
import asyncio
import json
import os
from pathlib import Path

from hejo.planner import SYSTEM
from test_loop import ScriptPlanner, click, control_task, finish_of, setup


def _events(tid):
    d = Path(os.environ["HEJO_RUNS"]) / tid
    return [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines()]


def _go(batches, **mac_kw):
    async def go():
        brain, mac = await setup(ScriptPlanner(batches), **mac_kw)
        got = await control_task({"type": "task", "text": "123 곱하기 45"})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    return asyncio.run(go())


def test_prompt_says_prior_results_are_not_mine():
    assert "already on screen" in SYSTEM and "clear first" in SYSTEM


def test_auto_ink_when_planner_skips_it():
    f, mac = _go([[{"op": "stop", "ok": True, "answer": "5535"}]], display="5535")
    assert f["ok"] and f["answer"] == "5535"
    inks = [i for i in mac.executed if i["op"] == "ink"]
    assert len(inks) == 1 and inks[0]["text"] == "5535"
    auto = [e for e in _events(f["task_id"]) if e["type"] == "auto_ink"]
    assert auto and auto[0]["ok"] is True


def test_no_auto_ink_when_planner_inked():
    f, mac = _go([[{"op": "ink", "text": "5535", "x": 10, "y": 10}],
                  [{"op": "stop", "ok": True, "answer": "5535"}]])
    assert f["ok"] and len([i for i in mac.executed if i["op"] == "ink"]) == 1
    assert not [e for e in _events(f["task_id"]) if e["type"] == "auto_ink"]


def test_failed_planner_ink_then_auto_ink_tried():
    # 플래너 ink 가 실패하면 inked 가 아니므로 stop 때 다시 보낸다. 그것도 실패해도 성공은 그대로.
    f, mac = _go([[{"op": "stop", "ok": True, "answer": "7"}]], fail_ops={"ink"})
    assert f["ok"] and f["answer"] == "7"
    auto = [e for e in _events(f["task_id"]) if e["type"] == "auto_ink"]
    assert auto and auto[0]["ok"] is False and auto[0]["error"]


def test_no_auto_ink_on_failure_or_empty_answer():
    f, mac = _go([[{"op": "stop", "ok": False, "answer": "cannot"}]])
    assert not f["ok"] and not [i for i in mac.executed if i["op"] == "ink"]
    f, mac = _go([[{"op": "stop", "ok": True, "answer": ""}]])
    assert f["ok"] and not [i for i in mac.executed if i["op"] == "ink"]


def test_auto_ink_at_stop_position():
    """TASK_speed: 플래너는 ink 를 따로 쓰지 않고 stop 에 자리를 준다. 브레인이 그 자리에 답을 쓴다."""
    f, mac = _go([[{"op": "stop", "ok": True, "answer": "5535", "x": 300, "y": 200}]], display="5535")
    inks = [i for i in mac.executed if i["op"] == "ink"]
    assert f["ok"] and len(inks) == 1 and (inks[0]["x"], inks[0]["y"]) == (300, 200)
    assert "Do not add a separate \"ink\"" in SYSTEM


def test_repeated_memo_is_not_stacked():
    """TASK_speed: 모델이 이미 있는 메모를 되풀이하면 쌓지 않는다(입력이 불어나지 않게)."""
    from hejo.server import Brain, Task
    b = Brain(lambda: None)
    t = Task(task_id="t", text="x", source="text", log=None)
    b._log = lambda *a, **k: None
    b._add_memo(t, "가나 3줄")
    b._add_memo(t, "가나 3줄")
    b._add_memo(t, "다라")
    assert t.memos == ["가나 3줄", "다라"] and "never repeat" in SYSTEM
