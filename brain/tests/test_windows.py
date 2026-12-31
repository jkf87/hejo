"""윈도우판: 127.0.0.1 TCP + 실행마다 새 토큰, 앱 hello 의 os 로 지시문·안전 관문을 가른다. 맥 동작은 바뀌지 않는다."""
import asyncio
import json

import pytest

from hejo import planner, safety, server
from hejo.protocol import encode


def test_mac_prompt_untouched():
    assert planner.SYSTEMS["mac"] is planner.SYSTEM
    assert planner.SYSTEM.startswith("Control a Mac")
    assert "cmd+f" in planner.SYSTEM               # 맥 지시문의 카카오톡 길은 그대로
    w = planner.SYSTEMS["windows"]
    assert w.startswith("Control a Windows 11 PC")
    assert "cmd+" not in w and "KakaoTalk" in w     # 윈도는 카카오톡을 열지 말라고만 한다


def test_planner_picks_prompt(monkeypatch):
    got = {}
    import hejo.codex_client as cc
    monkeypatch.setattr(cc, "make_client", lambda system, schema, backend=None, **kw: got.setdefault("s", system) and None)
    planner.CodexPlanner(os_name="windows")   # caps 없음(box 모르는 앱) → 본문 + 「표시하지 못한다」 한 줄(TASK_winbox 3)
    assert got["s"] == planner.SYSTEM_WIN + planner.NO_BOX_RULE
    got.clear()
    planner.CodexPlanner()
    assert got["s"] == planner.SYSTEM + planner.NO_BOX_RULE
    got.clear()
    planner.CodexPlanner(os_name="beos")
    assert got["s"] == planner.SYSTEM + planner.NO_BOX_RULE


@pytest.mark.parametrize("item,ctx,win", [
    ({"op": "hotkey", "keys": ["shift", "delete"]}, "", "delete"),
    ({"op": "hotkey", "keys": ["ctrl", "d"]}, "", "delete"),
    ({"op": "press", "key": "delete"}, "", "delete"),
    ({"op": "hotkey", "keys": ["win", "r"]}, "", "terminal"),
    ({"op": "hotkey", "keys": ["ctrl", "enter"]}, "", "send"),
    ({"op": "open_app", "name": "PowerShell"}, "", "terminal"),
    ({"op": "open_app", "name": "명령 프롬프트"}, "", "terminal"),
    ({"op": "text", "text": "del /s /q E:\\x"}, "", "terminal"),
    ({"op": "text", "text": "Remove-Item x"}, "", "terminal"),
    ({"op": "click", "x": 1, "y": 1}, "Windows Terminal", "terminal"),
    ({"op": "click", "x": 1, "y": 1}, "제거", "delete"),        # 맥 판정(설정의 글꼴 「제거」)
    ({"op": "text", "text": "17 x 23 = 391"}, "", None),
    ({"op": "text", "text": "안녕하세요"}, "", None),
    ({"op": "hotkey", "keys": ["ctrl", "n"]}, "", None),
    ({"op": "press", "key": "escape"}, "", None),
    ({"op": "open_app", "name": "계산기"}, "", None),
])
def test_windows_gate(item, ctx, win):
    assert safety.check(item, ctx, 0, "windows") == win
    # 맥 판정은 os 인자를 주지 않은 옛 호출과 같다
    assert safety.check(item, ctx, 0, "mac") == safety.check(item, ctx, 0)


def test_windows_gate_never_looser_than_mac():
    items = [({"op": "hotkey", "keys": ["cmd", "delete"]}, ""), ({"op": "text", "text": "rm -rf /"}, ""),
             ({"op": "click", "x": 1, "y": 1}, "보내기"), ({"op": "open_app", "name": "Terminal"}, ""),
             ({"op": "text", "text": "x"}, "비밀번호 칸")]
    for it, ctx in items:
        assert safety.check(it, ctx, 0) is not None
        assert safety.check(it, ctx, 0, "windows") == safety.check(it, ctx, 0)


def test_split_by_gate_os():
    items = [{"op": "press", "key": "delete"}]
    assert server._split_by_gate(items, [""], 0.0)[0][1] is None
    assert server._split_by_gate(items, [""], 0.0, "windows")[0][1][0] == "delete"


async def _hello(port, msg):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(encode(msg))
    await w.drain()
    try:
        line = await asyncio.wait_for(r.readline(), 2)
    finally:
        w.close()
    return line


def test_tcp_token(tmp_path, monkeypatch):
    conn = tmp_path / "brain.json"
    monkeypatch.setenv("HEJO_TCP", "0")
    monkeypatch.setenv("HEJO_CONN", str(conn))

    async def main():
        b = server.Brain(lambda: None)
        await b.start()
        d = json.loads(conn.read_text())
        assert d["host"] == "127.0.0.1" and len(d["token"]) == 32
        assert b.server.sockets[0].getsockname()[0] == "127.0.0.1"
        # 토큰이 없거나 다르면 끊는다
        assert await _hello(d["port"], {"type": "hello", "role": "mac", "v": 1}) == b""
        assert await _hello(d["port"], {"type": "hello", "role": "mac", "v": 1, "token": "x" * 32}) == b""
        # 맞으면 status 를 받고, os 가 기록된다
        line = await _hello(d["port"], {"type": "hello", "role": "mac", "v": 1, "token": d["token"], "os": "windows"})
        assert json.loads(line)["type"] == "status"
        assert b.mac_os == "windows"
        await b.close()
        assert not conn.exists()
        # 다시 켜면 토큰이 바뀐다
        b2 = server.Brain(lambda: None)
        await b2.start()
        assert json.loads(conn.read_text())["token"] != d["token"]
        await b2.close()

    asyncio.run(main())


def test_control_uses_tcp(tmp_path, monkeypatch):
    conn = tmp_path / "brain.json"
    monkeypatch.setenv("HEJO_TCP", "0")
    monkeypatch.setenv("HEJO_CONN", str(conn))
    from hejo import control

    async def main():
        b = server.Brain(lambda: None)
        await b.start()
        st = await asyncio.to_thread(control.status)
        assert st["running"] is True and st["socket"] == str(conn)
        await b.close()
        st = await asyncio.to_thread(control.status)
        assert st["running"] is False

    asyncio.run(main())


def test_new_window_cut_windows_keys():
    for keys in (["ctrl", "n"], ["ctrl", "shift", "n"], ["cmd", "n"]):
        items = [{"op": "hotkey", "keys": keys}, {"op": "text", "text": "x"}]
        assert server.cut_after_new_window(items) == items[:1]
    assert len(server.cut_after_new_window([{"op": "hotkey", "keys": ["ctrl", "t"]}, {"op": "text", "text": "x"}])) == 2


def test_windows_prompt_has_main_rules():
    w = planner.SYSTEM_WIN
    for s in ("Act, do not ask back", "login page of a website", "After ctrl+n or ctrl+shift+n end the batch",
              "Never stop because web search"):
        assert s in w


def test_windows_prompt_has_correction_rules():
    assert "<correction>" in planner.SYSTEM_WIN and "아까 그거" in planner.SYSTEM_WIN


@pytest.mark.parametrize("label,want", [
    ("지우기(C)", None), ("입력 지우기(CE)", None), ("Clear (C)", None), ("지우기 (AC)", None),
    ("지우기", "delete"), ("기록 지우기(C)", "delete"), ("모두 지우기", "delete"), ("파일 지우기(C) 후 삭제", "delete"),
])
def test_calculator_clear_key_is_not_delete(label, want):
    for os_name in ("mac", "windows"):
        assert safety.check({"op": "click", "x": 1, "y": 1}, label, 0, os_name) == want
