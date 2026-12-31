"""삭제 확인 설정. 실제 화면·네트워크 없이 앱과 브레인이 주고받는 JSON까지 확인한다."""
import asyncio

import pytest

from fakemac import FakeMac
from hejo import safety
from hejo.server import Brain, _split_by_gate, refuse_items
from test_fix_w5_1 import CtxPlanner, L, STOP, events, run

CLICK = {"op": "click", "x": 100, "y": 100}
CMD_DELETE = {"op": "hotkey", "keys": ["cmd", "delete"]}
CAPS = ["read_name", "send_guard", "front_title"]


@pytest.mark.parametrize("os_name,item,label", [
    ("mac", CLICK, "파일 삭제"),
    ("mac", CLICK | {"expect_name": "지우기"}, "click: click"),
    ("mac", {"op": "drag"}, "문서 → 휴지통"),
    ("mac", CLICK, "디스크 포맷"),
    ("mac", CMD_DELETE, ""),
    ("mac", {"op": "hotkey", "keys": ["cmd", "option", "delete"]}, ""),
    ("mac", {"op": "hotkey", "keys": ["cmd", "backspace"]}, ""),
    ("windows", {"op": "hotkey", "keys": ["shift", "delete"]}, ""),
    ("windows", {"op": "hotkey", "keys": ["ctrl", "d"]}, ""),
    ("windows", {"op": "press", "key": "delete"}, ""),
    ("windows", {"op": "press", "key": "del"}, ""),
    ("windows", {"op": "press", "key": "forwarddelete"}, ""),
])
def test_only_delete(os_name, item, label):
    assert _split_by_gate([item], [label], os_name=os_name)[0][1][0] == "delete"
    assert _split_by_gate([item], [label], os_name=os_name, confirm_delete=False) == [([item], None)]


@pytest.mark.parametrize("name,on,off", [
    ("계정 삭제", "delete", "account"), ("계정 영구 제거", "delete", "account"),
    ("Delete my account", "delete", "account"), ("Remove account", "delete", "account"),
    ("회원 탈퇴", None, "account"), ("구독 해지", "pay", "pay"),
    ("결제 수단 삭제", "delete", "pay"), ("삭제하고 보내기", "send", "send"),
    ("비밀번호 삭제", "delete", "password"), ("터미널 초기화", "delete", "terminal"),
    ("댓글 삭제", "delete", "account"), ("구독 삭제", "delete", "pay"),
])
def test_overlap(name, on, off):
    assert safety.check(CLICK, name) == on
    for item, label in [(CLICK, name), (CLICK | {"expect_name": name}, "click: click")]:
        gate = _split_by_gate([item], [label], said="계정 삭제와 탈퇴", confirm_delete=False)[0][1]
        assert gate[0] == off
    assert safety.name_guard(name, "", "button", confirm_delete=False) == off
    assert safety.strict_guard("", "unread", name, "", on or off, confirm_delete=False) == off


@pytest.mark.parametrize("item,label,category", [
    (CMD_DELETE, "계정 삭제", "account"),
    (CMD_DELETE, "삭제하고 보내기", "send"),
    ({"op": "press", "key": "delete"}, "결제 수단", "pay"),
    ({"op": "hotkey", "keys": ["shift", "delete"]}, "비밀번호", "password"),
    ({"op": "hotkey", "keys": ["shift", "delete"]}, "PowerShell", "terminal"),
    ({"op": "hotkey", "keys": ["ctrl", "enter"]}, "삭제", "send"),
    ({"op": "hotkey", "keys": ["win", "r"]}, "삭제", "terminal"),
    ({"op": "text", "text": "rm document"}, "삭제", "terminal"),
    ({"op": "text", "text": "Remove-Item document"}, "", "terminal"),
    ({"op": "text", "text": "delete password"}, "", "password"),
    ({"op": "text", "text": "글"}, "삭제 비밀번호", "password"),
    ({"op": "text", "text": "삭제"}, "", None),
    (CLICK, "PowerShell 삭제", "terminal"),
    (CLICK, "검색 지우기", None),
])
def test_other_protections(item, label, category):
    assert safety.check(item, label, os_name="windows", confirm_delete=False) == category


def test_unchanged_exceptions_and_blocks():
    for enabled in [True, False]:
        assert safety.check({"op": "press", "key": "delete"}, confirm_delete=enabled) is None
        assert safety.name_guard("구독", "", "link", confirm_delete=enabled) is None
        assert safety.name_guard("저장", "저장해 줘", "button", confirm_delete=enabled) is None
        assert safety.name_guard("검색 지우기", "", "button", confirm_delete=enabled) is None
    assert safety.blocked([{"op": "press", "key": "enter"}], ["비밀번호 삭제"])
    assert refuse_items([{"op": "hotkey", "keys": ["ctrl", "shift", "i"]}], ["삭제"], "", set())


class Pipe:
    """상대 StreamReader에 한 줄씩 전달한다. 양쪽 모두 실제 인코더·디코더를 쓴다."""
    def __init__(self, reader):
        self.reader = reader

    def write(self, data):
        self.reader.feed_data(data)

    async def drain(self):
        await asyncio.sleep(0)

    def close(self):
        self.reader.feed_eof()


async def connect(brain, caps=CAPS, os_name="mac", **kwargs):
    app = FakeMac(None, caps=caps, **kwargs)
    reader, app.r = asyncio.StreamReader(limit=2**22), asyncio.StreamReader(limit=2**22)
    app.w = Pipe(reader)
    asyncio.create_task(brain.handle(reader, Pipe(app.r)))
    app.loop_task = asyncio.create_task(app._loop())
    await app.send({"type": "hello", "role": "mac", "os": os_name, "caps": caps})
    await app.send({"type": "screen", "w": 1000, "h": 600})
    return app


@pytest.mark.parametrize("env,default", [(None, True), ("0", False), ("false", True), ("1", True)])
def test_settings_per_connection(monkeypatch, env, default):
    if env is None:
        monkeypatch.delenv("HEJO_CONFIRM_DELETE", raising=False)
    else:
        monkeypatch.setenv("HEJO_CONFIRM_DELETE", env)

    async def go():
        brain = Brain(None)
        first = await connect(brain)
        assert brain.confirm_delete is default
        for enabled in [True, False, not default]:
            await first.send({"type": "settings", "confirm_delete": enabled, "extra": False})
            await first.send({"type": "settings", "extra": True})
            for invalid in (0, 1, "false", "true", None, [], {}):
                await first.send({"type": "settings", "confirm_delete": invalid})
                assert brain.confirm_delete is enabled
        other = await connect(brain, caps=[], os_name="windows")
        assert brain.confirm_delete is default and brain.mac_os == "windows"
        await first.send({"type": "settings", "confirm_delete": not default})
        await brain.on_control(None, {"type": "settings", "confirm_delete": not default})
        assert brain.confirm_delete is default
        await first.close()
        await other.close()
        await brain.close()
    run(go())


async def execute(items, label="", names=(), enabled=False, caps=CAPS, switch=None, **kwargs):
    planner = CtxPlanner([(items + [STOP("완료")], "")], {"click100": label})
    brain = Brain(lambda: planner, L(settle_delay=0, settle_gap=0.01, confirm_wait=1))
    app = await connect(brain, caps=caps, names_at=list(names), confirm="deny" if switch is None else "none", **kwargs)
    try:
        await app.send({"type": "settings", "confirm_delete": enabled})
        await brain.start_task(None, "진행해 줘")
        if switch is not None:
            async with asyncio.timeout(3):
                while not app.confirms:
                    await asyncio.sleep(0.01)
            await app.send({"type": "settings", "confirm_delete": switch})
            app.confirm_policy = "deny"
            await app.send({"type": "confirm_reply", "id": app.confirms[0]["id"], "allow": True})
        await asyncio.wait_for(brain.job, 5)
        log = events(brain.task.task_id)
        finish = next(e for e in log if e["type"] == "finish")
        skips = [e for e in log if e["type"] == "confirm_skip"]
        for e in skips:
            assert set(e) == {"dir", "type", "cat", "t", "t_log"}
            assert e["dir"] == "internal" and e["cat"] == "delete" and e["t"] > 0
        return finish, app, skips
    finally:
        await app.close()
        await brain.close()


@pytest.mark.parametrize("label,expected,found,category", [
    ("", "", "문서 삭제", None),
    ("", "", "회원 탈퇴", "account"),
    ("", "", "계정 삭제", "account"),
    ("", "", "결제 수단 삭제", "pay"),
    ("", "", "삭제하고 보내기", "send"),
    ("삭제", "", "삭제", None),
    ("", "파일을 영구 삭제하는 단추", None, None),
    ("계정 삭제", "", None, "account"),
    ("결제 수단", "파일을 영구 삭제하는 단추", None, "pay"),
    ("", "삭제", "결제 수단 삭제", "pay"),
    ("", "삭제", "회원 탈퇴", "account"),
    ("", "삭제", ("결제 수단을 삭제하는 단추", "other"), "pay"),
    ("결제 수단 삭제", "", ("결제 수단 삭제", "link"), "pay"),
    ("삭제", "", ("참고 문서 삭제 방법", "link"), None),
    ("파일 영구 삭제 단추", "", "비밀번호", "password"),
    ("파일 영구 삭제 단추", "", "보내기", "send"),
])
def test_name_paths(label, expected, found, category):
    item = CLICK | ({"expect_name": expected} if expected else {})
    finish, app, skips = run(execute([item], label, [found]))
    clicks = [it for it in app.executed if it["op"] == "click"]
    if category:
        assert finish["error"] == "confirm denied: " + category
        assert len(app.confirms) == 1 and not clicks and not skips
    else:
        assert finish["ok"] and not app.confirms and len(clicks) == len(skips) == 1
    assert [w.pattern for w in app.guard_words] == safety.guard_words()
    assert all(not k.startswith("_guard") for m in app.action_msgs for it in m["items"] for k in it)


def test_skip_per_action_and_old_app():
    finish, app, skips = run(execute([CMD_DELETE, {"op": "press", "key": "delete"}, CLICK],
                                     "삭제", caps=[], os_name="windows"))
    assert finish["ok"] and not app.confirms and len(skips) == 3
    assert not any("guard_account" in it for it in app.executed)


def test_on_denial_does_not_skip():
    finish, app, skips = run(execute([CLICK], "삭제", ["삭제"], enabled=True))
    assert finish["error"] == "confirm denied: delete" and not app.executed and not skips


def test_unlabelled_windows_terminal_is_not_skipped():
    finish, app, skips = run(execute([CLICK], names=["PowerShell 삭제"], os_name="windows"))
    assert finish["error"] == "confirm denied: terminal" and not app.executed and not skips


def test_disabled_does_not_log_an_existing_exemption():
    finish, app, skips = run(execute([CLICK], names=["검색 지우기"]))
    assert finish["ok"] and not app.confirms and not skips


def test_right_click_cannot_defer_payment_to_a_left_click_guard():
    item = CLICK | {"button": "right", "expect_name": "결제 수단 삭제"}
    assert _split_by_gate([item], [""], read_name=True, confirm_delete=False)[0][1][0] == "pay"


@pytest.mark.parametrize("enabled", [True, False])
def test_live_toggle_within_plan(enabled):
    finish, app, skips = run(execute([CLICK, CMD_DELETE], "결제", enabled=enabled, switch=not enabled))
    assert "[결제]" in app.confirms[0]["text"]
    if enabled:
        assert finish["ok"] and len(app.confirms) == 1 and len(skips) == 1
    else:
        assert finish["error"] == "confirm denied: delete" and len(app.confirms) == 2 and not skips


def test_send_guard_still_asks_and_later_skip_is_not_logged():
    finish, app, skips = run(execute([{"op": "press", "key": "return"}, CMD_DELETE],
                                     front={"messenger": True, "title": "대화창"}))
    assert finish["error"] == "confirm denied: send" and not skips
    assert "받는 곳" in app.confirms[0]["text"] and not app.sent
