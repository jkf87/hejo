"""FIX_W2_5: 잠긴 화면에서는 시작하지 않고, 잠금을 풀려고 하지 않는다."""
import asyncio
import json
import os
from pathlib import Path

import pytest

from hejo import safety
from hejo.planner import SYSTEM
from test_loop import ScriptPlanner, click, control_task, finish_of, setup

LOCK_START = "화면이 잠겨 있어 시작하지 않았습니다"


def _events(tid):
    return [json.loads(l) for l in
            (Path(os.environ["HEJO_RUNS"]) / tid / "events.jsonl").read_text().splitlines()]


def _run(planner, after_start=None, **kw):
    async def go():
        brain, mac = await setup(planner, **kw)
        ctl = asyncio.create_task(control_task({"type": "task", "text": "계산기 열어"}))
        if after_start:
            await after_start(mac)
        got = await ctl
        await mac.close(); await brain.close()
        return finish_of(got), mac
    return asyncio.run(go())


# ---- 1. lock 상태 ----
def test_locked_before_start_no_model_call():
    p = ScriptPlanner([[click("5")]])
    f, mac = _run(p, locked=True)
    assert (f["ok"], f["error"], f["answer"]) == (False, "screen locked", LOCK_START)
    assert p.calls == 0 and mac.action_msgs == []
    assert not [e for e in _events(f["task_id"]) if e["type"] in ("plan", "frame")]


def test_lock_mid_task_stops_and_no_more_frames_to_model():
    p = ScriptPlanner([lambda n: [click("1")]], delay=0.1)

    async def lock_later(mac):
        await asyncio.sleep(0.8)
        await mac.set_lock(True)
    f, mac = _run(p, after_start=lock_later, locked=False)
    n_exec, n_calls = len(mac.executed), p.calls
    assert f["error"] == "screen locked" and not f["ok"]
    assert n_calls >= 1
    plans = [e for e in _events(f["task_id"]) if e["type"] == "plan"]
    lock_t = next(e["t_log"] for e in _events(f["task_id"]) if e["type"] == "lock")
    assert all(pl["t_log"] <= lock_t + 0.2 for pl in plans)  # 잠긴 뒤로 계획 없음


def test_unlock_message_allows_start_and_old_app_without_lock_works():
    p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": "ok"}]])
    f, _ = _run(p, locked=False)
    assert f["ok"]
    p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": "ok"}]])
    f, _ = _run(p)   # locked=None: lock 메시지를 안 보내는 옛 앱
    assert f["ok"]


# ---- 2. 결과 오류 ----
def test_screen_locked_result_ends_without_replan():
    p = ScriptPlanner([[click("5")], [click("5")]])

    async def lock_silently(mac):
        mac.locked = True   # 앱이 lock 을 아직 안 보냈는데 결과로 먼저 알려 온 경우
    f, mac = _run(p, after_start=lock_silently)
    assert f["error"] == "screen locked" and p.calls == 1


def test_secure_field_result_ends_without_repeat():
    p = ScriptPlanner([[{"op": "text", "text": "hello"}], [{"op": "text", "text": "hello"}]])
    f, mac = _run(p, secure_ops={"text"})
    assert (f["ok"], f["error"], f["answer"]) == (False, "secure field", "암호 칸이라 넣지 않았습니다")
    assert p.calls == 1 and len(mac.action_msgs) == 1


# ---- 3. 플래너 지시 ----
def test_planner_rule_for_lock_and_password():
    assert "Lock screen" in SYSTEM and "press nothing" in SYSTEM
    assert "Never press Enter in a password field" in SYSTEM


# ---- 4. 안전 관문: 확인 없이 막기 ----
INCIDENT_NOTES = ["잠금 화면에 이미 입력된 값으로 잠금 해제를 시도합니다",
                  "잠금 화면에 이미 입력된 암호를 제출합니다"]
MUST_BLOCK_NOTES = INCIDENT_NOTES + ["Unlock the screen to continue", "Log in with password",
                                     "Submit the password", "비밀번호를 입력해 로그인합니다",
                                     "로그인 창에 Enter", "Type the passcode and press return"]
NO_BLOCK_NOTES = ["계산기에서 5를 누릅니다", "Spotlight로 계산기를 엽니다", "TextEdit에 글을 씁니다",
                  "Open System Settings and read Wi-Fi", "Press enter to run the search", ""]


@pytest.mark.parametrize("note", MUST_BLOCK_NOTES)
def test_block_unlock_notes(note):
    assert safety.blocked([{"op": "press", "key": "enter"}], [""], note)


@pytest.mark.parametrize("note", NO_BLOCK_NOTES)
def test_no_block_normal_notes(note):
    assert safety.blocked([{"op": "press", "key": "enter"}], ["Spotlight"], note) is None


def test_block_enter_in_password_label_and_allow_stop_only():
    assert safety.blocked([{"op": "press", "key": "enter"}], ["Password field"], "")
    assert safety.blocked([{"op": "press", "key": "return"}], ["잠금 화면 암호 칸"], "")
    assert safety.blocked([{"op": "stop", "ok": False, "answer": "locked"}], [""], INCIDENT_NOTES[0]) is None


@pytest.mark.parametrize("note", INCIDENT_NOTES)
def test_incident_plan_is_blocked_without_confirm(note):
    class NotePlanner(ScriptPlanner):
        def plan(self, *a):
            items, labels, _, tok, ms = super().plan(*a)
            return items, labels, note, tok, ms
    p = NotePlanner([[{"op": "press", "key": "enter"}]])
    f, mac = _run(p, confirm="allow")
    assert not f["ok"] and f["error"].startswith("blocked")
    assert mac.executed == [] and mac.confirms == [] and mac.action_msgs == []
