"""W7: 화면 동작 회귀 시험. 실제 화면·키·마우스 없음(가짜 맥 + 임시 소켓)."""
import asyncio
import json
import os
from pathlib import Path

from fakemac import FakeMac
from hejo import safety
from hejo.planner import SCHEMA, SYSTEM, build_prompt, parse
from hejo.protocol import clean_item, sock_path
from hejo.server import Brain, Limits, ink_fits

from test_loop import ScriptPlanner, click, control_task, finish_of, run


class HistPlanner(ScriptPlanner):
    """받은 history 를 남긴다."""

    def __init__(self, batches, labels=None):
        super().__init__(batches, labels)
        self.hist = []

    def plan(self, text, frame_path, w, h, history):
        self.hist.append([(list(s.items), list(s.results)) for s in history])
        return super().plan(text, frame_path, w, h, history)


async def setup(planner, limits=None, **mac_kw):
    brain = Brain(lambda: planner, limits or Limits(frame_wait=2, result_wait=3, confirm_wait=0.5))
    await brain.start()
    mac = FakeMac(sock_path(), **mac_kw)
    await mac.connect()
    await asyncio.sleep(0.05)
    return brain, mac


def events(task_id):
    d = Path(os.environ["HEJO_RUNS"]) / task_id
    return [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines()]


# ---------- 실패 뒤 처리 (04_menu_b 6.7초, 02_twoapps_b 12.6초) ----------

def test_fail_skips_rest_and_replans():
    async def go():
        p = HistPlanner([[click("1"), {"op": "text", "text": "x"}, click("2")],
                         [{"op": "stop", "ok": True, "answer": "done"}]])
        brain, mac = await setup(p, fail_ops={"text"})
        got = await control_task({"type": "task", "text": "t"})
        await mac.close(); await brain.close()
        return got, mac, p
    got, mac, p = run(go())
    f = finish_of(got)
    assert f["ok"], f
    # 실패한 text 뒤의 click("2")는 실행되지 않았다
    assert [i["op"] for i in mac.executed if i["op"] != "ink"] == ["click"], mac.executed
    assert mac.display == "1"
    # 새 화면으로 다시 계획했고, 두 번째 호출은 실패·skipped 를 본다
    assert p.calls == 2
    res = p.hist[1][0][1]
    assert [r.get("ok") for r in res] == [True, False, False]
    assert res[1]["error"] == "failed" and res[2]["error"] == "skipped", res
    ev = events(f["task_id"])
    assert any(e["type"] == "result" and e.get("error") == "skipped" for e in ev)


def test_history_prompt_shows_skipped():
    from hejo.planner import Step
    s = Step([click("1"), {"op": "press", "key": "n"}], [{"ok": False, "error": "failed"}, {"ok": False, "error": "skipped"}])
    pr = build_prompt("t", 1056, 660, [s])
    assert "FAIL(failed), FAIL(skipped)" in pr


# ---------- 끌기 (03_drag_a·03_drag_b·07_finder_b) ----------

def test_drag_clean_item():
    c = clean_item({"op": "drag", "x": 10, "y": 20, "x2": 2000, "y2": -5}, 1056, 660)
    assert c == {"op": "drag", "x": 10, "y": 20, "x2": 1055, "y2": 0}, c
    assert clean_item({"op": "drag", "x": 10, "y": 20}, 1056, 660) is None
    assert clean_item({"op": "drag", "x": 10, "y": 20, "x2": "a", "y2": 3}, 1056, 660) is None


def test_drag_gate_trash():
    d = {"op": "drag", "x": 1, "y": 1, "x2": 9, "y2": 9}
    assert safety.check(d, "보고서.txt → 휴지통") == "delete"
    assert safety.check(d, "file → Trash") == "delete"
    assert safety.check(d, "계산기 제목 막대 → 화면 왼쪽 아래") is None


def test_drag_gate_end_label():
    d = {"op": "drag", "x": 1, "y": 1, "x2": 9, "y2": 9}
    assert safety.check(d, "사진 → 메일 보내기 창") == "send"
    assert safety.check(d, "휴지통 → 바탕화면") == "delete"   # 시작점도 본다


def test_drag_confirm_denied_not_run():
    async def go():
        dr = {"op": "drag", "x": 100, "y": 100, "x2": 1000, "y2": 600}
        p = ScriptPlanner([[dr], [{"op": "stop", "ok": True, "answer": "x"}]], labels={"drag100": "a.txt → 휴지통"})
        brain, mac = await setup(p, confirm="deny")
        got = await control_task({"type": "task", "text": "끌어"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert not f["ok"] and f["error"] == "confirm denied: delete", f
    assert mac.confirms and not mac.executed


def test_drag_precheck_counts_as_coord():
    from hejo.server import COORD_OPS
    assert "drag" in COORD_OPS


# ---------- 없는 앱 (10_missing 두 번) ----------

def test_open_app_other_language_then_stop():
    async def go():
        p = ScriptPlanner([[{"op": "open_app", "name": "푸른고래노트"}],
                           [{"op": "open_app", "name": "Blue Whale Note"}],
                           [{"op": "open_app", "name": "푸른"}]])
        brain, mac = await setup(p, missing_apps={"푸른고래노트", "Blue Whale Note", "푸른"})
        got = await control_task({"type": "task", "text": "푸른고래노트 열어"})
        await mac.close(); await brain.close()
        return got, mac, p
    got, mac, p = run(go())
    f = finish_of(got)
    assert not f["ok"] and f["error"] == "app not found", f
    assert "푸른고래노트" in f["answer"] and "Blue Whale Note" in f["answer"], f["answer"]
    assert "설치하지" in f["answer"]
    assert p.calls == 2  # 세 번째는 묻지 않는다


def test_open_app_second_try_ok():
    async def go():
        p = ScriptPlanner([[{"op": "open_app", "name": "계산기"}],
                           [{"op": "open_app", "name": "Calculator"}],
                           [{"op": "stop", "ok": True, "answer": "열었음"}]])
        brain, mac = await setup(p, missing_apps={"계산기"})
        got = await control_task({"type": "task", "text": "계산기 열어"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert f["ok"], f
    assert [i.get("name") for i in mac.executed if i["op"] == "open_app"] == ["Calculator"]


def test_prompt_rules_present():
    assert "other language" in SYSTEM and "install" in SYSTEM
    drags = [o for o in SCHEMA["properties"]["items"]["items"]["anyOf"] if o["properties"]["op"]["enum"][0] == "drag"]
    assert any(all(k in o["required"] for k in ("x2", "y2")) for o in drags)
    assert any("path" in o["required"] for o in drags)


# ---------- 읽은 뒤 맨 위로 되돌리고 답 (01_a·01_b·08_b) ----------

def _scroll(d, px=600):
    return {"op": "scroll", "x": 500, "y": 300, "dir": d, "px": px}


def test_scroll_back_before_answer():
    async def go():
        p = ScriptPlanner([[_scroll("down")], [_scroll("down", 500)],
                           [{"op": "ink", "text": "가\n나", "x": 100, "y": 100},
                            {"op": "stop", "ok": True, "answer": "가\n나"}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "읽어"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"]
    ops = [(i["op"], i.get("dir"), i.get("px")) for i in mac.executed]
    back = [o for o in ops if o[0] == "scroll" and o[1] == "up"]
    assert back and sum(o[2] for o in back) >= 1100, ops   # 굴린 만큼 이상 되돌린다(넘쳐도 맨 위에서 멈춘다)
    assert ops.index(back[-1]) < [o[0] for o in ops].index("ink"), ops   # 되돌린 뒤 답을 붙인다


def test_no_scroll_back_after_click():
    async def go():
        p = ScriptPlanner([[_scroll("down")], [click("5")],
                           [{"op": "stop", "ok": True, "answer": "5"}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"]
    assert not [i for i in mac.executed if i["op"] == "scroll" and i["dir"] == "up"], mac.executed


def test_chat_scan_up_restores_down():
    async def go():
        p = ScriptPlanner([[{"op": "scan", "x": 500, "y": 300, "dir": "up", "count": 2, "px": 400}],
                           [{"op": "stop", "ok": True, "answer": "본 것"}]])
        brain, mac = await setup(p, pages=4)
        got = await control_task({"type": "task", "text": "대화 읽어"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"]
    downs = [i for i in mac.executed if i["op"] == "scroll" and i["dir"] == "down"]
    assert downs and sum(i["px"] for i in downs) >= 800, mac.executed


# ---------- 글자 이름표 (08_a·08_b·01_b) ----------

def test_ink_style_clean():
    base = {"op": "ink", "text": "가", "x": 1, "y": 2}
    assert clean_item({**base, "style": "label"}, 100, 100)["style"] == "label"
    assert clean_item({**base, "style": "hand"}, 100, 100)["style"] == "hand"
    assert "style" not in clean_item({**base, "style": "fancy"}, 100, 100)
    assert "style" not in clean_item({**base, "style": None}, 100, 100)


def test_label_fits():
    assert ink_fits("391")
    assert ink_fits("가\n나")
    assert ink_fits("\n".join(["가" * 60] * 12))
    assert not ink_fits("\n".join(["가"] * 13))
    assert not ink_fits("가" * 61)
    assert not ink_fits("")


def test_auto_ink_multiline_answer():
    async def go():
        p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": "첫째 줄\n둘째 줄"}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"]
    inks = [i for i in mac.executed if i["op"] == "ink"]
    assert inks and inks[0]["text"] == "첫째 줄\n둘째 줄"


def test_no_auto_ink_for_very_long_answer():
    async def go():
        ans = "\n".join(f"{i}번째 줄" for i in range(20))
        p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": ans}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"]
    assert not [i for i in mac.executed if i["op"] == "ink"]


def test_parse_drag_and_style():
    data = {"note": "", "memo": "", "items": [
        {"op": "drag", "label": "a → b", "x": 1, "y": 2, "x2": 3, "y2": 4},
        {"op": "ink", "label": None, "text": "x", "x": 5, "y": 6, "style": "label"},
        {"op": "stop", "ok": True, "answer": "x"}]}
    items, labels, _ = parse(data, 1056, 660)
    assert items[0] == {"op": "drag", "x": 1, "y": 2, "x2": 3, "y2": 4}
    assert items[1]["style"] == "label" and labels[0] == "a → b"
