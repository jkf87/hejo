"""TASK_box: 테두리(box), 코드로 페이지 바꾸기 막기, 긴 글 대기, 멀리 놓인 이름표. 실제 화면·키 없음(가짜 맥)."""
import asyncio

from hejo import safety
from hejo.planner import (NO_BOX_RULE, SYSTEM, SYSTEM_WIN, CodexPlanner, Step, _short, build_prompt, parse, schema_for,
                                 system_for)
from hejo.protocol import clean_item, code_url
from hejo.server import (BOX_UNSUPPORTED, CODE_REFUSED, CODE_REFUSED_NO_BOX, DEVTOOLS_REFUSED, Limits,
                                continues_marks, refuse_items, result_wait)

from test_loop import ScriptPlanner, control_task, finish_of, run
from test_parity_w7 import HistPlanner, events, setup

W, H = 1056, 660
CAPS_BOX = ["front_title", "send_guard", "path", "box"]
JS = ("javascript:void(()=>{const groups=[[/grouped.query attention|\\bGQA\\b/i]];"
      "document.querySelectorAll('p').forEach(p=>p.style.outline='3px solid red')})()")


# ---------- 규격 ----------

def test_box_clean_orders_and_clamps():
    c = clean_item({"op": "box", "x": 500, "y": 300, "x2": 100, "y2": -5, "color": "Blue", "text": "가\n나"}, W, H)
    assert c == {"op": "box", "x": 100, "y": 0, "x2": 500, "y2": 300, "color": "blue", "text": "가 나"}, c
    c = clean_item({"op": "box", "x": 10, "y": 10, "x2": 2000, "y2": 2000}, W, H)
    assert (c["x2"], c["y2"], c["color"]) == (W - 1, H - 1, "red") and "text" not in c


def test_box_tiny_grows_and_bad_rejected():
    c = clean_item({"op": "box", "x": 10, "y": 10, "x2": 11, "y2": 10}, W, H)
    assert c["x2"] - c["x"] >= 4 and c["y2"] - c["y"] >= 4
    for bad in ({"op": "box", "x": 1, "y": 1}, {"op": "box", "x": 1, "y": 1, "x2": "3", "y2": 4},
                {"op": "box", "x": 1, "y": 1, "x2": True, "y2": 4}):
        assert clean_item(bad, W, H) is None, bad
    assert clean_item({"op": "box", "x": 1, "y": 1, "x2": 9, "y2": 9, "color": "purple"}, W, H)["color"] == "red"
    assert len(clean_item({"op": "box", "x": 1, "y": 1, "x2": 9, "y2": 9, "text": "가" * 99}, W, H)["text"]) == 40


def test_parse_keeps_many_boxes_and_stop():
    items, _, _ = parse({"note": "", "memo": "", "items": [
        {"op": "box", "x": 10, "y": 10, "x2": 100, "y2": 40, "color": "red", "text": "①"},
        {"op": "box", "x": 10, "y": 60, "x2": 100, "y2": 90, "color": "red", "text": ""},
        {"op": "stop", "ok": True, "answer": "두 곳에 테두리를 둘렀어요", "x": 10, "y": 120}]}, W, H)
    assert [i["op"] for i in items] == ["box", "box", "stop"]
    assert "text" not in items[1]
    assert _short(items[0]) == "box(10,10->100,40 red)"


def test_box_is_not_gated():
    b = clean_item({"op": "box", "x": 1, "y": 1, "x2": 50, "y2": 50, "text": "삭제 단추"}, W, H)
    assert safety.check(b, "삭제 단추") is None and safety.check(b, "", os_name="windows") is None


# ---------- caps 에 따라 지시문·출력 틀 ----------

def _ops(schema):
    return {o["properties"]["op"]["enum"][0] for o in schema["properties"]["items"]["items"]["anyOf"]}


def test_schema_and_prompt_follow_caps():
    assert "box" in _ops(schema_for("mac", CAPS_BOX)) and "box" in system_for("mac", CAPS_BOX)
    for os_name, caps in (("mac", ()), ("mac", ["front_title", "send_guard", "path"]), ("windows", ["path"]), ("windows", ())):
        assert "box" not in _ops(schema_for(os_name, caps)), (os_name, caps)
        assert '"box"' not in system_for(os_name, caps), (os_name, caps)
    assert "drag" in _ops(schema_for("mac", CAPS_BOX))
    # 윈도 앱이 언젠가 box 를 알리면 윈도 지시문 + box 규칙
    assert system_for("windows", ["box"]).startswith(SYSTEM_WIN) and "box" in system_for("windows", ["box"])


def test_code_rule_in_both_prompts():
    for s in (SYSTEM, SYSTEM_WIN):
        assert "Never type javascript: or data: URLs" in s
        assert 'FAIL "front changed"' in s


def test_planner_gets_caps_only_with_box():
    seen = []

    def factory(os_name="mac", caps=()):
        seen.append((os_name, tuple(caps)))
        return ScriptPlanner([[{"op": "stop", "ok": True, "answer": "x"}]])

    async def go(caps):
        from hejo.server import Brain
        from hejo.protocol import sock_path
        from fakemac import FakeMac
        brain = Brain(factory, Limits(frame_wait=2, result_wait=3, confirm_wait=0.5))
        await brain.start()
        mac = FakeMac(sock_path(), caps=caps)
        await mac.connect(); await asyncio.sleep(0.05)
        await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
    run(go(CAPS_BOX))
    run(go(["front_title", "send_guard", "path"]))
    assert seen[0][1] and "box" in seen[0][1] and seen[1] == ("mac", ())


def test_codex_planner_uses_box_schema(monkeypatch):
    got = {}
    import hejo.codex_client as cc

    def fake_make(system, schema, backend=None, **kw):
        got["system"], got["schema"] = system, schema

        class C:
            def close(self):
                pass
        return C()
    monkeypatch.setattr(cc, "make_client", fake_make)
    CodexPlanner(caps=CAPS_BOX)
    assert "box" in _ops(got["schema"]) and "box" in got["system"]
    CodexPlanner()
    assert "box" not in _ops(got["schema"])
    CodexPlanner(os_name="windows", caps=["path"])
    assert "box" not in _ops(got["schema"]) and got["system"] == SYSTEM_WIN + NO_BOX_RULE


# ---------- 코드로 페이지 바꾸기 ----------

def test_code_url_variants():
    for t in (JS, "javascript:alert(1)", "  JavaScript:alert(1)", "\njavascript:1", "java script:x", "JAVA\tSCRIPT:x",
              "j\u200ba\u00a0vascript :x", "\u2028javascript:x", "vbscript:x", "data:text/html,<b>x</b>",
              "DATA: text/html;base64,PGI+", "data:application/xhtml+xml,<x/>", "data:image/svg+xml,<svg onload=x>"):
        assert code_url(t), repr(t)
    for t in ("function f(){ return 1 }", "<script>alert(1)</script>", 'console.log("javascript:")',
              "https://example.com/javascript:", "const s = 'data:text/html'", "자바스크립트: 배우기",
              "data:image/png;base64,AAAA", ""):
        assert not code_url(t), repr(t)


def test_refuse_items():
    lab = [""] * 3
    assert refuse_items([{"op": "click", "x": 1, "y": 1}, {"op": "text", "text": JS}], lab, "테두리", CAPS_BOX) == CODE_REFUSED
    assert refuse_items([{"op": "text", "text": "javascript:1"}], lab, "x", ["path"]) == CODE_REFUSED_NO_BOX
    assert refuse_items([{"op": "text", "text": "function f(){}"}], lab, "메모장에 코드 써 줘", CAPS_BOX) is None
    assert refuse_items([{"op": "hotkey", "keys": ["cmd", "option", "i"]}], lab, "표시해", CAPS_BOX) == DEVTOOLS_REFUSED
    assert refuse_items([{"op": "hotkey", "keys": ["ctrl", "shift", "j"]}], lab, "표시해", []) == DEVTOOLS_REFUSED
    assert refuse_items([{"op": "press", "key": "f12"}], lab, "표시해", []) == DEVTOOLS_REFUSED
    assert refuse_items([{"op": "hotkey", "keys": ["cmd", "option", "i"]}], lab, "개발자 도구 열어 줘", CAPS_BOX) is None
    assert refuse_items([{"op": "hotkey", "keys": ["cmd", "option", "c"]}], lab, "서식 복사", CAPS_BOX) is None
    assert refuse_items([{"op": "click", "x": 1, "y": 1}], ["개발자 도구"], "표시해", CAPS_BOX) == DEVTOOLS_REFUSED
    assert refuse_items([{"op": "box", "x": 1, "y": 1, "x2": 9, "y2": 9}], lab, "표시해", ["path"]) == BOX_UNSUPPORTED


def test_javascript_url_not_sent_and_planner_told():
    async def go():
        p = HistPlanner([[{"op": "click", "x": 355, "y": 69, "button": "left", "count": 1},
                          {"op": "hotkey", "keys": ["cmd", "a"]}, {"op": "text", "text": JS}],
                         [{"op": "box", "x": 100, "y": 100, "x2": 400, "y2": 160, "color": "red", "text": "①"},
                          {"op": "stop", "ok": True, "answer": "테두리를 둘렀어요", "x": 100, "y": 200}]])
        brain, mac = await setup(p, caps=CAPS_BOX)
        got = await control_task({"type": "task", "text": "아니 실제로 빨간색으로 테두리를 둘러주라고."})
        await mac.close(); await brain.close()
        return got, mac, p
    got, mac, p = run(go())
    f = finish_of(got)
    assert f["ok"], f
    assert not mac.texts and not any(i["op"] in ("click", "hotkey") for i in mac.executed)
    items, res = p.hist[1][0]
    assert res[0]["error"] == CODE_REFUSED
    boxes = [i for i in mac.executed if i["op"] == "box"]
    assert len(boxes) == 1 and boxes[0]["fresh"] is True
    ev = events(f["task_id"])
    assert any(e.get("type") == "refused" for e in ev)


def test_javascript_three_times_ends():
    async def go():
        p = ScriptPlanner([lambda n: [{"op": "text", "text": f"javascript:void({n})"}]])
        brain, mac = await setup(p, caps=CAPS_BOX)
        got = await control_task({"type": "task", "text": "빨간 테두리"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert not f["ok"] and f["error"].startswith("refused") and not mac.texts, f


def test_code_into_editor_is_typed():
    code = "function add(a, b) {\n  return a + b;\n}"
    async def go():
        p = ScriptPlanner([[{"op": "click", "x": 300, "y": 300, "button": "left", "count": 1}, {"op": "text", "text": code}],
                           [{"op": "stop", "ok": True, "answer": "썼어요"}]])
        brain, mac = await setup(p, caps=CAPS_BOX)
        got = await control_task({"type": "task", "text": "메모장에 자바스크립트 더하기 함수 코드를 써 줘"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    assert finish_of(got)["ok"] and [t["text"] for t in mac.texts] == [code]


# ---------- box 보내기·이어 그리기 ----------

def test_boxes_and_stop_in_one_call():
    async def go():
        p = ScriptPlanner([[{"op": "box", "x": 100, "y": 100, "x2": 400, "y2": 160, "color": "red", "text": "①"},
                            {"op": "box", "x": 100, "y": 200, "x2": 400, "y2": 260, "color": "red", "text": "②"},
                            {"op": "stop", "ok": True, "answer": "두 곳에 테두리", "x": 420, "y": 100}]])
        brain, mac = await setup(p, caps=CAPS_BOX)
        got = await control_task({"type": "task", "text": "중요한 부분 마크업 해 줘"})
        await mac.close(); await brain.close()
        return got, mac, p
    got, mac, p = run(go())
    assert finish_of(got)["ok"] and p.calls == 1
    boxes = [i for i in mac.executed if i["op"] == "box"]
    assert [b.get("fresh") for b in boxes] == [True, None]
    # 첫 box 만 fresh. 답 이름표(ink)는 상자 뒤에 붙는다
    assert [i["op"] for i in mac.executed] == ["box", "box", "ink"]


def test_more_marks_keeps_old_boxes():
    assert continues_marks("하나 더 표시해 줘") and continues_marks("표도 표시해") and continues_marks("one more")
    assert not continues_marks("페이지에서 중요한 부분 마크업 해 줘") and not continues_marks("빨간 테두리 둘러")

    async def go():
        p = ScriptPlanner([[{"op": "box", "x": 1, "y": 1, "x2": 50, "y2": 50}, {"op": "stop", "ok": True, "answer": "x"}]])
        brain, mac = await setup(p, caps=CAPS_BOX)
        await control_task({"type": "task", "text": "하나 더 표시해 줘"})
        await mac.close(); await brain.close()
        return mac
    mac = run(go())
    assert [i.get("fresh") for i in mac.executed if i["op"] == "box"] == [False]


def test_box_to_app_without_caps_refused():
    async def go():
        p = HistPlanner([[{"op": "box", "x": 1, "y": 1, "x2": 50, "y2": 50}], [{"op": "stop", "ok": False, "answer": "못 함"}]])
        brain, mac = await setup(p, caps=["front_title", "send_guard", "path"])
        got = await control_task({"type": "task", "text": "테두리"})
        await mac.close(); await brain.close()
        return got, mac, p
    got, mac, p = run(go())
    assert not any(i["op"] == "box" for i in mac.executed)
    assert p.hist[1][0][1][0]["error"] == BOX_UNSUPPORTED


def test_box_after_scroll_no_scroll_back():
    """읽기만 하다 끝내면 굴린 만큼 되돌리지만, 상자를 그린 묶음은 되돌리지 않는다(상자가 엉뚱한 곳을 가리키게 된다)."""
    async def go():
        p = ScriptPlanner([[{"op": "scroll", "x": 500, "y": 300, "dir": "down", "px": 400}],
                           [{"op": "box", "x": 1, "y": 1, "x2": 50, "y2": 50}, {"op": "stop", "ok": True, "answer": "여기"}]])
        brain, mac = await setup(p, caps=CAPS_BOX)
        await control_task({"type": "task", "text": "표 어디 있어?"})
        await mac.close(); await brain.close()
        return mac
    mac = run(go())
    assert [i["op"] for i in mac.executed] == ["scroll", "box", "ink"], mac.executed


# ---------- 긴 글 ----------

def test_result_wait_grows_with_text():
    L = Limits()
    assert result_wait(L, [{"op": "click"}]) == L.result_wait
    w697 = result_wait(L, [{"op": "click"}, {"op": "text", "text": "x" * 697}])
    assert w697 >= L.result_wait + 697 * 0.04, w697   # 앱이 한 글자에 약 0.028~0.04초


def test_long_text_not_cut_by_timeout():
    async def go():
        p = ScriptPlanner([[{"op": "text", "text": "가" * 100}, {"op": "press", "key": "return"}],
                           [{"op": "stop", "ok": True, "answer": "썼어요"}]])
        # 기본 대기 0.5초, 동작마다 0.4초 → 글 100자에 1초 더 주면 끝난다
        brain, mac = await setup(p, Limits(frame_wait=2, result_wait=0.5, confirm_wait=0.5, text_char_wait=0.01),
                                 caps=CAPS_BOX, action_delay=0.4)
        got = await control_task({"type": "task", "text": "메모에 써"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert f["ok"], f
    assert not mac.cancels or all(c.get("reason") != "result timeout" for c in mac.cancels)
    msg = next(m for m in mac.action_msgs if any(i["op"] == "text" for i in m["items"]))
    assert msg["expire_s"] > 0.5 * 0.75


# ---------- 멀리 놓인 이름표 ----------

def test_far_ink_reported_to_planner():
    async def go():
        p = HistPlanner([[{"op": "ink", "x": 100, "y": 600, "text": "① 중요"}],
                         [{"op": "stop", "ok": True, "answer": "표시했어요"}]])
        brain, mac = await setup(p, caps=CAPS_BOX, report_ink=True)
        await control_task({"type": "task", "text": "중요한 부분 마크업 해 줘"})
        await mac.close(); await brain.close()
        return p
    p = run(go())
    res = p.hist[1][0][1][0]
    assert res["ok"] and "ink shown away from 100,600" in res["info"] and "use box" in res["info"], res
    prompt = build_prompt("x", W, H, [Step([{"op": "ink", "x": 100, "y": 600, "text": "a"}], [res])])
    assert "ok(ink shown away" in prompt


def test_near_ink_not_reported():
    async def go():
        # rect [1010,60,200,70] on 1512x945 → 프레임 약 (705,42). 가리킨 점 (720,60) 은 그 안
        p = HistPlanner([[{"op": "ink", "x": 720, "y": 60, "text": "답"}], [{"op": "stop", "ok": True, "answer": "x"}]])
        brain, mac = await setup(p, caps=CAPS_BOX, report_ink=True)
        await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return p
    p = run(go())
    assert "info" not in p.hist[1][0][1][0]


def test_far_ink_then_stop_same_batch_bounced_once():
    async def go():
        p = HistPlanner([[{"op": "ink", "x": 100, "y": 600, "text": "① 중요"},
                          {"op": "stop", "ok": True, "answer": "표시했어요"}],
                         [{"op": "box", "x": 50, "y": 580, "x2": 300, "y2": 620},
                          {"op": "stop", "ok": True, "answer": "테두리를 둘렀어요"}]])
        brain, mac = await setup(p, caps=CAPS_BOX, report_ink=True)
        got = await control_task({"type": "task", "text": "중요한 부분 마크업 해 줘"})
        await mac.close(); await brain.close()
        return got, mac, p
    got, mac, p = run(go())
    f = finish_of(got)
    assert f["ok"] and f["answer"] == "테두리를 둘렀어요" and p.calls == 2, f
    assert "not done" in p.hist[1][-1][1][0]["error"]


# ---------- TASK_winbox: 윈도 앱도 box 를 알린다, 모르는 앱은 헤매지 않고 끝낸다 ----------
def _win_app_caps():
    import pathlib
    import re
    src = (pathlib.Path(__file__).parents[2] / "win/app/Conn.cs").read_text(encoding="utf-8")
    m = re.search(r"string\[\] Caps = \{([^}]*)\}", src)
    return re.findall(r'"([a-z_]+)"', m[1])


def test_windows_app_announces_box():
    caps = _win_app_caps()
    assert "box" in caps and "path" in caps
    assert "box" in _ops(schema_for("windows", caps))
    s = system_for("windows", caps)
    assert s.startswith(SYSTEM_WIN) and '"box"' in s and "이 판은 화면에 표시하지 못합니다" not in s


def test_no_box_app_ends_instead_of_wandering():
    from hejo.planner import NO_BOX_RULE
    for os_name in ("windows", "mac"):
        s = system_for(os_name, ["front_title", "path"])
        assert s.endswith(NO_BOX_RULE) and "이 판은 화면에 표시하지 못합니다" in s
        assert "snipping" in s and "drawing app" in s and '"box"' not in s
    assert NO_BOX_RULE.strip().count("\n") == 0   # 한 줄
    assert NO_BOX_RULE not in system_for("windows", ["box"])
