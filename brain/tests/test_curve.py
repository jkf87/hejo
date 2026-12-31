"""TASK_curve: 한 번 누른 채 여러 점을 지나가는 끌기(drag path). 실제 화면·키·마우스 없음(가짜 맥 + 임시 소켓)."""
import math

from hejo import safety
from hejo.codex_client import to_pixels
from hejo.planner import (SCHEMA, SCHEMA_NO_PATH, SYSTEM, SYSTEM_WIN, Step, _short, build_prompt, parse)
from hejo.protocol import PATH_MAX, clean_item, split_path

from test_loop import ScriptPlanner, control_task, finish_of, run
from test_parity_w7 import events, setup

W, H = 1056, 660


def circle(cx=500, cy=300, r=80, n=16):
    pts = [[round(cx + r * math.cos(2 * math.pi * i / n)), round(cy + r * math.sin(2 * math.pi * i / n))] for i in range(n)]
    return pts + [pts[0]]


# ---------- 규격 검사 ----------

def test_path_sets_ends():
    c = clean_item({"op": "drag", "path": [[10, 20], [30.7, 40], [50, 60]]}, W, H)
    assert c == {"op": "drag", "x": 10, "y": 20, "x2": 50, "y2": 60, "path": [[10, 20], [30, 40], [50, 60]]}, c


def test_path_overrides_given_ends():
    c = clean_item({"op": "drag", "x": 1, "y": 1, "x2": 2, "y2": 2, "path": [[10, 20], [50, 60]]}, W, H)
    assert (c["x"], c["y"], c["x2"], c["y2"]) == (10, 20, 50, 60)


def test_path_count_limits():
    assert clean_item({"op": "drag", "path": [[1, 1]]}, W, H) is None
    assert clean_item({"op": "drag", "path": []}, W, H) is None
    assert clean_item({"op": "drag", "path": [[1, 1]] * PATH_MAX}, W, H) is not None
    assert clean_item({"op": "drag", "path": [[1, 1]] * (PATH_MAX + 1)}, W, H) is None


def test_path_bad_numbers():
    for bad in ([[1, 1], [float("nan"), 2]], [[1, 1], [float("inf"), 2]], [[1, 1], [True, 2]],
                [[1, 1], ["3", 2]], [[1, 1], [1, 2, 3]], [[1, 1], 5], [[1, 1], None], "1,1 2,2", {"a": 1}):
        assert clean_item({"op": "drag", "path": bad}, W, H) is None, bad


def test_path_off_screen_rejected_not_clamped():
    # x,y 는 화면 끝으로 당겨 맞추지만, 눌린 채 지나가는 점은 하나라도 화면 밖이면 동작을 버린다(더 엄하게).
    assert clean_item({"op": "drag", "path": [[10, 10], [-1, 50], [20, 20]]}, W, H) is None
    assert clean_item({"op": "drag", "path": [[10, 10], [W + 1, 50]]}, W, H) is None
    assert clean_item({"op": "drag", "path": [[10, 10], [50, H + 5]]}, W, H) is None
    c = clean_item({"op": "drag", "path": [[0, 0], [W, H]]}, W, H)   # 끝 줄은 한 픽셀 안으로
    assert c["path"] == [[0, 0], [W - 1, H - 1]]


def test_no_path_is_straight_drag():
    assert clean_item({"op": "drag", "x": 1, "y": 2, "x2": 3, "y2": 4, "path": None}, W, H) == \
        {"op": "drag", "x": 1, "y": 2, "x2": 3, "y2": 4}


def test_parse_keeps_path_and_label():
    items, labels, _ = parse({"note": "", "memo": "", "items": [
        {"op": "drag", "path": circle(), "label": "연필 동그라미"}]}, W, H)
    assert items[0]["path"][0] == items[0]["path"][-1] and len(items[0]["path"]) == 17
    assert labels == ["연필 동그라미"]


def test_split_path():
    segs = split_path({"op": "drag", "id": "a1", "x": 0, "y": 0, "x2": 0, "y2": 0, "path": circle(n=24)})
    assert len(segs) == 12 and all("path" not in s for s in segs)
    assert all(a["x2"] == b["x"] and a["y2"] == b["y"] for a, b in zip(segs, segs[1:]))   # 이어진다
    assert (segs[0]["x"], segs[0]["y"]) == (segs[-1]["x2"], segs[-1]["y2"])               # 닫힌 원
    assert len(split_path({"op": "drag", "path": [[1, 1], [2, 2], [3, 3]]})) == 2


# ---------- 좌표 바꾸기(모델 화면 → 프레임 픽셀) ----------

def test_to_pixels_converts_every_path_point_and_end():
    d = {"items": [{"op": "drag", "path": [[0, 0], [500, 500], [1000, 1000]]},
                   {"op": "drag", "x": 0, "y": 0, "x2": 500, "y2": 1000}]}
    out = to_pixels(d, W, H, "norm1000")
    assert out["items"][0]["path"] == [[0, 0], [528, 330], [W, H]]
    assert (out["items"][1]["x2"], out["items"][1]["y2"]) == (528, H)
    c = clean_item(out["items"][0], W, H)
    assert c["path"][-1] == [W - 1, H - 1]
    bad = to_pixels({"items": [{"op": "drag", "path": [[0, 0], [float("nan"), 1]]}]}, W, H, "norm1000")
    assert clean_item(bad["items"][0], W, H) is None


# ---------- 지시문·출력 틀 ----------

def _drags(schema):
    return [o for o in schema["properties"]["items"]["items"]["anyOf"] if o["properties"]["op"]["enum"][0] == "drag"]


def test_prompt_and_schema():
    assert "path" in SYSTEM and "12-24 points" in SYSTEM and "ㅇ" in SYSTEM
    assert "path" in SYSTEM_WIN                # 윈도 앱도 한 획 끌기를 한다
    assert any("path" in o["required"] for o in _drags(SCHEMA))
    assert not any("path" in o["properties"] for o in _drags(SCHEMA_NO_PATH))
    assert len(_drags(SCHEMA_NO_PATH)) == 1


def test_history_line_shows_path():
    a = clean_item({"op": "drag", "path": circle()}, W, H)
    assert _short(a) == f"drag({a['x']},{a['y']}->{a['x2']},{a['y2']} path 17 pts)"
    assert "path 17 pts" in build_prompt("t", W, H, [Step([a], [{"ok": True}])])


# ---------- 안전 관문 ----------

def test_gate_same_as_drag_on_path():
    p = clean_item({"op": "drag", "path": [[10, 10], [50, 80], [900, 600]]}, W, H)
    assert safety.check(p, "보고서.txt → 휴지통") == "delete"     # 휴지통 위에서 뗌(끝 점)
    assert safety.check(p, "사진 → 보내기 단추") == "send"         # 보내기 단추 위에서 뗌
    assert safety.check(p, "휴지통 → 바탕화면") == "delete"
    assert safety.check(p, "연필로 동그라미") is None
    assert safety.check(p, "보고서.txt → 휴지통", os_name="windows") == "delete"


def test_path_drag_to_trash_asks_and_denied_not_run():
    async def go():
        dr = {"op": "drag", "x": 100, "y": 100, "x2": 1000, "y2": 600, "path": [[100, 100], [500, 300], [1000, 600]]}
        p = ScriptPlanner([[dr], [{"op": "stop", "ok": True, "answer": "x"}]], labels={"drag100": "a.txt → 휴지통"})
        brain, mac = await setup(p, confirm="deny", caps=["front_title", "send_guard", "path"])
        got = await control_task({"type": "task", "text": "끌어"})
        await mac.close(); await brain.close()
        return got, mac
    got, mac = run(go())
    f = finish_of(got)
    assert not f["ok"] and f["error"] == "confirm denied: delete", f
    assert mac.confirms and not mac.executed


# ---------- 앱 능력(caps)에 따라 보내는 꼴 ----------

def _draw(caps):
    async def go():
        dr = clean_item({"op": "drag", "path": circle(n=20)}, W, H)
        p = ScriptPlanner([[dr], [{"op": "stop", "ok": True, "answer": "그렸어요"}]])
        brain, mac = await setup(p, caps=caps)
        got = await control_task({"type": "task", "text": "동그라미"})
        await mac.close(); await brain.close()
        return got, mac
    return run(go())


def test_app_with_path_caps_gets_one_stroke():
    got, mac = _draw(["front_title", "send_guard", "path"])
    assert finish_of(got)["ok"]
    drags = [i for i in mac.executed if i["op"] == "drag"]
    assert len(drags) == 1 and len(drags[0]["path"]) == 21


def test_app_without_path_caps_gets_straight_drags():
    for caps in (None, ["front_title", "send_guard"]):     # 옛 맥 앱·윈도 앱
        got, mac = _draw(caps)
        f = finish_of(got)
        assert f["ok"], f
        drags = [i for i in mac.executed if i["op"] == "drag"]
        assert len(drags) == 12 and not any("path" in d for d in drags), drags
        assert all(a["x2"] == b["x"] and a["y2"] == b["y"] for a, b in zip(drags, drags[1:]))
        tid = f["task_id"]
        res = [e for e in events(tid) if e.get("type") == "result" and "." in str(e.get("id"))]
        assert len(res) == 12 and len({str(e["id"]).split(".")[0] for e in res}) == 1


def test_fold_results():
    from hejo.server import _fold_results
    items = [{"id": "a1", "op": "click"}, {"id": "a2", "op": "drag"}, {"id": "a3", "op": "click"}]
    res = [{"id": "a1", "ok": True}, {"id": "a2.0", "ok": True, "t_start": 1.0}, {"id": "a2.1", "ok": False, "error": "boom"},
           {"id": "a2.2", "ok": False, "error": "skipped"}, {"id": "a3", "ok": False, "error": "skipped"}]
    out = _fold_results(items, res, {"a2": 3})
    assert [(r["id"], r["ok"], r.get("error")) for r in out] == [("a1", True, None), ("a2", False, "boom"), ("a3", False, "skipped")]
    assert out[1]["t_start"] == 1.0
