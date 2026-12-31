"""FIX_W7_1: 확인 창이 앱을 멈추게 하고, 버려진 동작이 나중에 실행될 수 있던 문제. 가짜 맥 + 임시 소켓."""
import asyncio

from fakemac import FakeMac
from hejo import safety
from hejo.protocol import decode, encode, sock_path
from hejo.server import Brain, Limits, fail_answer

from test_loop import ScriptPlanner, click, control_task, finish_of, run

MENU = {"op": "click", "x": 175, "y": 11, "button": "left", "count": 1}


async def setup(planner, limits=None, **mac_kw):
    brain = Brain(lambda: planner, limits or Limits(frame_wait=2, result_wait=1.0, confirm_wait=0.4))
    await brain.start()
    mac = FakeMac(sock_path(), **mac_kw)
    await mac.connect()
    await asyncio.sleep(0.05)
    return brain, mac


# ---------- 확인 창 답 없음 ----------

def test_confirm_no_answer_closes_window_and_next_task_runs():
    async def go():
        p = ScriptPlanner([[{"op": "click", "x": 700, "y": 300, "button": "left", "count": 1},
                            {"op": "stop", "ok": True, "answer": "x"}]], labels={"click700": "Send button"})
        brain, mac = await setup(p, confirm="silent")
        got1 = await control_task({"type": "task", "text": "보내"})
        p2 = ScriptPlanner([[click("5"), {"op": "stop", "ok": True, "answer": "5"}]])
        brain.planner_factory = lambda: p2
        got2 = await control_task({"type": "task", "text": "5"})
        await mac.close(); await brain.close()
        return got1, got2, mac
    got1, got2, mac = run(go())
    f1, f2 = finish_of(got1), finish_of(got2)
    assert f1["error"] == "confirm timeout: send" and f1["answer"] == "확인 창에 답이 없어 하지 않았습니다.", f1
    assert [c["id"] for c in mac.confirm_closes] == [mac.confirms[0]["id"]], "답이 없으면 앱에 창을 닫으라고 보낸다"
    assert f2["ok"] and mac.display == "5", f2
    assert not any(i["op"] == "click" and i["x"] == 700 for i in mac.executed)


def test_confirm_timeout_answer_differs_from_denied():
    assert fail_answer("confirm timeout: delete") == "확인 창에 답이 없어 하지 않았습니다."
    assert "확인받지 못해" in fail_answer("confirm denied: delete")


# ---------- 버려진 동작 ----------

def test_cancel_sent_on_every_finish_and_new_task():
    async def go():
        brain, mac = await setup(ScriptPlanner([[click("1"), {"op": "stop", "ok": True, "answer": "1"}]]))
        await control_task({"type": "task", "text": "a"})
        brain.planner_factory = lambda: ScriptPlanner([[{"op": "stop", "ok": False, "answer": "못 함"}]])
        await control_task({"type": "task", "text": "b"})
        await mac.close(); await brain.close()
        return mac
    mac = run(go())
    reasons = [(c["reason"], c["task_id"] is None) for c in mac.cancels]
    # 작업마다: 시작할 때 전체 취소, 끝날 때(성공·실패) 그 작업 취소
    assert reasons == [("new task", True), ("finish", False), ("new task", True), ("finish", False)], reasons
    assert mac.cancels[1]["task_id"] == mac.finishes[0]["task_id"]


def test_cancel_sent_when_stopped():
    async def go():
        p = ScriptPlanner([lambda n: [click("1")] * 3], delay=0.05)
        brain, mac = await setup(p, action_delay=0.05)
        got = await control_task({"type": "task", "text": "x"}, stop_after=0.3)
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["error"] == "stopped by control"
    assert mac.cancels[-1]["reason"] == "finish" and mac.cancels[-1]["task_id"] == finish_of(got)["task_id"]


def test_no_result_sends_cancel_and_expire():
    async def go():
        brain, mac = await setup(ScriptPlanner([[click("1"), click("2")]]), mute_actions=True)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert not f["ok"]
    timeout = [c for c in mac.cancels if c["reason"] == "result timeout"]
    assert timeout and timeout[0]["task_id"] == f["task_id"], mac.cancels
    # 앱은 묶음을 받은 뒤 result_wait(1.0초)보다 짧게 지난 동작을 버린다
    assert all(0 < m["expire_s"] < 1.0 for m in mac.action_msgs), [m["expire_s"] for m in mac.action_msgs]
    # 포기한 묶음 뒤에는 새 묶음을 보내기 전에 취소가 먼저 간다(이벤트 순서는 앱 selftest 가 본다)
    assert mac.executed == []


# ---------- 안전 관문 오인 ----------

def test_format_menu_click_not_gated_by_label():
    assert safety.check(MENU, "포맷 메뉴") is None
    assert safety.check(MENU, "Format menu") is None
    assert safety.check(MENU, "포맷") is None


def test_format_with_device_still_gated():
    for lab in ("디스크 포맷", "USB 드라이브 포맷", "SD 카드 포맷", "Format Disk", "format the USB drive", "볼륨 포맷"):
        assert safety.check({"op": "click", "x": 1, "y": 300}, lab) == "delete", lab


def test_menu_items_inside_menu_still_gated():
    inside = {"op": "click", "x": 175, "y": 120, "button": "left", "count": 1}
    for lab, cat in (("삭제", "delete"), ("휴지통으로 이동", "delete"), ("디스크 포맷", "delete"), ("보내기", "send"),
                     ("Move to Trash", "delete"), ("Erase", "delete")):
        assert safety.check(inside, lab, menubar=20) == cat, lab


def test_menubar_click_by_coordinate_not_label():
    # 메뉴 막대 높이 안: 어떤 label 이어도 제목을 여는 것뿐
    assert safety.check(MENU, "삭제", menubar=20) is None
    assert safety.check(MENU, "Send", menubar=20) is None
    # 막대 아래면 label 로 본다
    assert safety.check({**MENU, "y": 25}, "삭제", menubar=20) == "delete"
    # 막대 높이를 모르면(옛 앱) 빼 주지 않는다
    assert safety.check(MENU, "삭제") == "delete"
    # 두 번 클릭·오른쪽 단추는 빼 주지 않는다
    assert safety.check({**MENU, "count": 2}, "삭제", menubar=20) == "delete"
    assert safety.check({**MENU, "button": "right"}, "삭제", menubar=20) == "delete"
    # 단축키·글자는 좌표가 없으니 그대로
    assert safety.check({"op": "hotkey", "keys": ["cmd", "delete"]}, "", menubar=20) == "delete"


def test_menubar_from_screen_message():
    async def go():
        p = ScriptPlanner([[MENU, {"op": "stop", "ok": True, "answer": "열림"}]], labels={"click175": "삭제"})
        brain, mac = await setup(p, menubar=33)   # 945pt 화면에 33pt → 660px 프레임에 23px
        got = await control_task({"type": "task", "text": "메뉴"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"] and mac.confirms == [], mac.confirms


# ---------- 비교 실행기용 ping ----------

async def _ping():
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "control", "v": 1}))
    w.write(encode({"type": "ping"}))
    await w.drain()
    while True:
        m = decode(await asyncio.wait_for(r.readline(), 5))
        if m and m["type"] == "pong":
            w.close()
            return m


def test_ping_answers_and_detects_dead_app():
    async def go():
        lim = Limits(frame_wait=2, result_wait=1.0, confirm_wait=0.4, ping_wait=0.3)
        brain, mac = await setup(ScriptPlanner([[]]), lim)
        ok = await _ping()
        mac.pong = False
        dead = await _ping()
        await mac.close(); await asyncio.sleep(0.05)
        gone = await _ping()
        await brain.close()
        return ok, dead, gone
    ok, dead, gone = run(go())
    assert ok["ok"] and not ok["busy"] and not ok["task"], ok
    assert not dead["ok"] and dead["error"] == "no pong"
    assert not gone["ok"] and gone["error"] == "mac app not connected"


def test_ping_app_script():
    import subprocess, sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[2] / "launch/ping_app.py"

    async def call():
        p = await asyncio.create_subprocess_exec(sys.executable, str(script), stdout=asyncio.subprocess.PIPE)
        out, _ = await p.communicate()
        return p.returncode, out.decode()

    async def go():
        lim = Limits(frame_wait=2, result_wait=1.0, confirm_wait=0.4, ping_wait=0.3)
        brain, mac = await setup(ScriptPlanner([[]]), lim)
        good = await call()
        mac.pong = False
        bad = await call()
        await mac.close(); await brain.close()
        return good, bad
    good, bad = run(go())
    assert good == (0, "pong ok\n"), good
    assert bad[0] == 1 and "no pong" in bad[1], bad
