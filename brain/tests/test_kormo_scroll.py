"""스크롤 자리와 다음 관찰. 서버 대신 _Call에서만 답을 넣고 실제 요청 본문을 검사한다."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from hejo import kormo
from hejo.planner import Step
from hejo.runlog import RunLog
from hejo.server import Brain, Limits, Task
from test_kormo import BROWSER, call_text, frame


WIN = [80, 120, 400, 300]
SCROLL = call_text("scroll", scroll_dy=-300)
DONE = call_text("finished", answer="ok")
SUCCESS = "Succeed: `scroll` by (dx=0, dy=-300) executed."


@pytest.fixture
def planner(monkeypatch):
    monkeypatch.setenv("HEJO_KORMO_DESK", "1")
    monkeypatch.setenv("HEJO_KORMO_CHAT", "1")
    monkeypatch.setattr(kormo.KormoPlanner, "_live_states", {})

    def make(*answers, live="ga"):
        replies = iter(answers)
        bodies = []

        def call(host, port, body, timeout):
            result = SimpleNamespace(text="", err=None, timings={}, t_end=time.monotonic(),
                                     wait=lambda timeout: result, cancel=lambda: None)
            if body.get("n_predict") != 0:
                bodies.append(body)
                result.text = next(replies)
            return result

        def render(msgs, tools):
            return "\n".join(m["content"] for m in msgs), "<image>"

        monkeypatch.setattr(kormo, "_Call", call)
        p = kormo.KormoPlanner(live=live, renderer=render)
        p.bodies = bodies
        return p
    return make


def step(p, image, history, ok=True, **ctx):
    w, h = image.size if isinstance(image, Image.Image) else (image["w"], image["h"])
    items, *_ = p.plan("read", image, w, h, history, ctx=ctx)
    history.append(Step(items, [{"ok": ok, "error": "" if ok else "blocked"}]))
    return items[0]


def feedback(p):
    return p.bodies[-1]["messages"][-1]["content"][0]["text"].split("\n<observation>")[0]


def assert_still(text):
    assert "Succeed: `scroll`" not in text
    line = next(line for line in text.splitlines() if "did not move" in line)
    assert "end" in line and "click" not in line and "hover" in line


def test_dock_click_then_scroll_uses_new_window_and_original_pixels(planner):
    p = planner(call_text("click", x=50, y=980), SCROLL, SCROLL)
    image = Image.new("RGB", (2400, 1400), "white")
    history = []
    click = step(p, image, history)
    assert (click["x"], click["y"]) == (120, 1372)
    assert step(p, image, history, front_rect=[1600, 100, 700, 900]) == {
        "op": "scroll", "x": 1950, "y": 550, "dir": "up", "px": 300}
    assert feedback(p) == "Succeed: `click` at (50, 980) executed."
    assert step(p, image, history) == {"op": "scroll", "x": 1200, "y": 700, "dir": "up", "px": 300}
    assert feedback(p) == SUCCESS and p.confirmed_scroll is None  # 창 정보가 사라져 전후 비교 불가


@pytest.mark.parametrize("r", [None, [], [5, 10, 500], "oops", [3, 20, None, 100],
                               [True, 0, 900, 100], [0, 0, float("inf"), 100], [0, 0, 200, float("nan")],
                               [-30, 0, 80, 90], [999, 0, 50, 200], [10, 600, 100, 100],
                               [0, 0, 40, 300], [0, 0, 300, 49], [0, 0, -100, 70]])
def test_bad_window_or_no_window_ignores_last_pointer(r):
    ctx = {"origin": (0, 0), "size": (1000, 600), "front_rect": r, "pointer": (3, 578)}
    items, why = kormo.tool_to_items("scroll", {"scroll_dy": 200}, ctx)
    assert why is None and items == [{"op": "scroll", "x": 500, "y": 300, "dir": "down", "px": 200}]


@pytest.mark.parametrize("ok,wait", [(True, False), (False, False), (True, True)])
def test_failed_hover_wait_or_stalled_scroll_releases_point(planner, ok, wait):
    pause = [call_text("wait", seconds=1)] if wait else []
    p = planner(call_text("hover", x=200, y=300), *pause, SCROLL, SCROLL)
    history, image = [], frame()
    step(p, image, history, ok=ok, front_rect=WIN)
    if wait:
        step(p, image, history, front_rect=WIN)
    item = step(p, image, history, front_rect=WIN)
    assert (item["x"], item["y"]) == ((200, 180) if ok and not wait else (280, 270))
    item = step(p, image, history, front_rect=WIN)
    assert (item["x"], item["y"]) == (280, 270)


@pytest.mark.parametrize("desk", ["0", "1"])
def test_browser_uses_page_instead_of_window_or_button(planner, monkeypatch, desk):
    monkeypatch.setenv("HEJO_KORMO_DESK", desk)
    p = planner(call_text("click", x=100, y=100), SCROLL, DONE)
    history, ctx = [], {"browser": BROWSER, "front_rect": WIN}
    step(p, frame(), history, **ctx)
    item = step(p, frame(), history, **ctx)
    assert (item["x"], item["y"]) == (500, 250)
    step(p, frame(box=(0, 460, 990, 600)), history, **ctx)  # 웹 바깥만 바뀜
    assert_still(feedback(p))


def test_browser_hover_and_clipped_windows_page(planner):
    p = planner(call_text("hover", x=200, y=300), SCROLL, SCROLL)
    history = []
    step(p, frame(), history, browser=BROWSER)
    item = step(p, frame(), history, browser=BROWSER)
    assert (item["x"], item["y"]) == (260, 170)
    item = step(p, frame(), history, browser={"front": True, "rect": [-100, 50, 800, 400]})
    assert (item["x"], item["y"]) == (350, 250)


@pytest.mark.parametrize("box", [None, (100, 125, 135, 137), (100, 125, 160, 145),
                                 (248, 190, 251, 207), (510, 0, 950, 600)])
def test_no_motion_clock_caret_or_other_window_do_not_count(planner, box):
    p = planner(SCROLL, DONE)
    history = []
    step(p, frame(), history, front_rect=WIN)
    step(p, frame(box=box), history, front_rect=WIN)
    assert_still(feedback(p))


def test_small_window_ignores_cursor_but_detects_page_motion(planner):
    p = planner(SCROLL, SCROLL, DONE)
    history = []
    win = [100, 100, 100, 80]
    image = Image.new("RGB", (1920, 1080), "white")
    step(p, image, history, front_rect=win)
    image.paste("black", (110, 110, 130, 130))
    step(p, image, history, front_rect=win)
    assert_still(feedback(p))
    image.paste("black", (110, 110, 190, 170))  # 전체의 0.3% 미만이지만 작은 창의 절반 이상
    step(p, image, history, front_rect=win)
    assert feedback(p) == SUCCESS


def test_hover_outside_front_window_compares_screen(planner):
    p = planner(call_text("hover", x=800, y=500), SCROLL, DONE)
    history = []
    step(p, frame(), history, front_rect=WIN)
    item = step(p, frame(), history, front_rect=WIN)
    assert (item["x"], item["y"]) == (800, 300)
    step(p, frame(box=(650, 100, 950, 510)), history, front_rect=WIN)
    assert feedback(p) == SUCCESS


@pytest.mark.parametrize("ctx", [{}, {"front_rect": WIN}, {"browser": BROWSER}])
def test_motion_preserves_exact_success_even_if_seq_matches(planner, ctx):
    p = planner(SCROLL, DONE)
    history = []
    step(p, frame(seq=7), history, **ctx)
    step(p, frame(seq=7, box=(105, 140, 450, 330)), history, **ctx)
    assert feedback(p) == SUCCESS


def test_scroll_success_keeps_deltas_and_navigation_suffix(planner):
    p = planner(call_text("scroll", scroll_dx=7, scroll_dy=200), DONE)
    history = []
    step(p, frame(), history, browser=BROWSER)
    step(p, frame(color=(40, 40, 40)), history, browser={**BROWSER, "url": "https://example.com/b"})
    assert feedback(p) == ("Succeed: `scroll` by (dx=7, dy=200) executed. "
                           "Page navigated to https://example.com/b.")


def test_failed_scroll_keeps_execution_error(planner):
    p = planner(SCROLL, DONE)
    history = []
    step(p, frame(), history, ok=False)
    step(p, frame(), history)
    assert feedback(p) == "Failed: `scroll` execution failed: blocked"


def test_page_wait_drops_comparison_but_retry_keeps_execution_feedback(planner, monkeypatch):
    monkeypatch.delenv("HEJO_KORMO_DESK")
    monkeypatch.setattr(kormo, "PAGE_WAITS", (0,))
    p = planner(SCROLL, call_text("unknown"), DONE)
    history = []
    step(p, frame(), history, browser=BROWSER)
    assert step(p, frame(), history, browser={"front": True}) == {"op": "inspect"}
    step(p, frame(), history, browser=BROWSER)
    tools = [m["content"][0]["text"] for m in p.bodies[-1]["messages"] if m["role"] == "tool"]
    assert len(tools) == 2 and tools[1].startswith("No action executed.")
    assert tools[0].startswith(SUCCESS) and p.confirmed_scroll is None


@pytest.mark.parametrize("live,prepare", [("ga", True), ("na2", True), ("na2", False)])
def test_prepared_and_prefetched_scroll_use_current_page_and_report_no_motion(planner, live, prepare):
    p = planner(SCROLL, DONE, live=live)
    p.prefetch(frame(seq=1), BROWSER)
    if prepare:
        p.prepare("read", frame(seq=1), BROWSER)
    history = []
    moved = {**BROWSER, "rect": [200, 140, 800, 400]}
    item = step(p, frame(seq=2), history, browser=moved)
    assert p.calls[0]["used"] == ("hit" if prepare else "prefetch")
    assert (item["x"], item["y"]) == (600, 340)
    step(p, frame(seq=3), history, browser=moved)
    assert len(p.bodies) == 2
    assert_still(feedback(p) if p.chat else p.bodies[-1]["prompt"]["prompt_string"])


@pytest.mark.parametrize("wants", [True, False])
def test_brain_forwards_only_current_frame_rect_to_browser_info_planner(tmp_path, wants):
    seen = []

    class Recorder:
        wants_browser = wants

        def plan(self, text, path, w, h, history, ctx=None):
            seen.append(ctx.get("front_rect"))
            return [], [], "", {}, 0

    async def run():
        brain = Brain(Recorder, Limits(max_calls=2))
        frames = iter([{**frame(seq=1), "front_rect": WIN, "browser": {"front": False}}, frame(seq=2)])

        async def settled(after):
            return next(frames)

        brain.settled_frame = settled
        log = RunLog("rect", tmp_path)
        try:
            await brain.loop(Task("rect", "read", "text", log), Recorder())
        finally:
            log.close()

    asyncio.run(run())
    assert seen == [WIN if wants else None, None]


# FIX_scroll_1 검수에서 재현한 창, 웹 영역, 동작
A = {"front_rect": [50, 50, 400, 300]}
B = {"front_rect": [550, 100, 400, 300]}
WEB = {"browser": {"front": True, "rect": [100, 50, 400, 300], "url": "a"}}
TAB1 = {"browser": {**WEB["browser"], "tabs": [{"active": True}, {}]}}
TAB2 = {"browser": {**WEB["browser"], "tabs": [{}, {"active": True}]}}
HOVER = call_text("hover", x=100, y=200)
DOWN = call_text("scroll", scroll_dy=200)
EXECUTED = "Succeed: `scroll` by (dx=0, dy=200) executed."
SWITCHES = [
    (A, B, (750, 250)),
    ({**A, "front_id": 10}, {**A, "front_id": 11}, (250, 200)),
    ({**A, "display_id": "left"}, {**A, "display_id": "right"}, (250, 200)),
    ({**A, "screen_gen": 1}, {**A, "screen_gen": 2}, (250, 200)),
    (WEB, B, (750, 250)),
    (WEB, {"browser": {**WEB["browser"], "rect": [500, 200, 400, 300]}}, (700, 350)),
    (WEB, {"browser": {**WEB["browser"], "url": "b"}}, (300, 200)),
    (TAB1, TAB2, (300, 200)),
]


@pytest.mark.parametrize("old,new,center", SWITCHES)
def test_switch_drops_hover_and_previous_sample(planner, old, new, center):
    p = planner(HOVER, DOWN, DOWN, DONE)
    history = []
    step(p, frame(), history, **old)
    item = step(p, frame(), history, **new)
    assert (item["x"], item["y"]) == center
    step(p, frame(), history, **old)
    suffix = " Page navigated to a." if new.get("browser", {}).get("url") == "b" else ""
    assert feedback(p) == EXECUTED + suffix and p.confirmed_scroll is None
    step(p, frame(box=(125, 80, 341, 281)), history, **new)
    suffix = " Page navigated to b." if new.get("browser", {}).get("url") == "b" else ""
    assert feedback(p) == EXECUTED + suffix and p.confirmed_scroll is None


def test_missing_browser_in_current_frame_ignores_old_web_area(planner):
    p = planner(DOWN, DOWN)
    p.set_browser(WEB["browser"])
    history = []
    for ctx, center in [(B, (750, 250)), ({}, (500, 300))]:
        item = step(p, frame(), history, **ctx)
        assert (item["x"], item["y"]) == center
    assert p.confirmed_scroll is None


@pytest.mark.parametrize("ctx,point,center", [(WEB, (140, 110), (300, 200)), (A, (100, 120), (250, 200))])
def test_hover_sticks_while_moving_and_releases_on_stall(planner, ctx, point, center):
    p = planner(HOVER, DOWN, DOWN, SCROLL, DOWN)
    history = []
    step(p, frame(), history, **ctx)
    for y in (180, 160, 140, 140):
        item = step(p, frame(box=(180, y, 300, y + 6)), history, **ctx)
        if len(history) < 5:
            assert (item["x"], item["y"]) == point
        else:
            assert (item["x"], item["y"]) == center
            assert_still(feedback(p))
        if len(history) in (3, 4):
            assert feedback(p) == EXECUTED and p.confirmed_scroll["px"] == 200


@pytest.mark.parametrize("intervening", [call_text("wait", seconds=1), call_text("click", x=100, y=200)])
def test_other_action_ends_scroll_sequence(planner, intervening):
    p = planner(HOVER, DOWN, intervening, DOWN)
    history = []
    for y in (180, 180, 160, 160):
        item = step(p, frame(box=(180, y, 300, y + 6)), history, **WEB)
    assert (item["x"], item["y"]) == (300, 200)


def test_small_tooltip_only_is_still(planner):
    p = planner(DOWN, DONE)
    history = []
    step(p, frame(), history, **A)
    step(p, frame(box=(125, 80, 275, 120)), history, **A)
    assert_still(feedback(p))
    assert p.confirmed_scroll is None


@pytest.mark.parametrize("lines", [1, 3])
def test_twenty_pixel_shift_in_sparse_window(planner, lines):
    p = planner(DOWN, DONE)
    history = []
    for y in (180, 160):
        im = Image.new("RGB", (1000, 600), "white")
        for i in range(lines):
            im.paste("black", (180, y + 40 * i, 300, y + 40 * i + 6))
        step(p, im, history, **A)
    assert feedback(p) == EXECUTED
    assert p.confirmed_scroll == history[0].items[0]


@pytest.mark.parametrize("lines,gap", [(2, 16), (2, 20), (3, 20), (4, 24)])
def test_sparse_text_can_overlap_after_scrolling(lines, gap):
    images = []
    for y in (60, 40):
        im = Image.new("L", (400, 300), 255)
        draw = ImageDraw.Draw(im)
        for i in range(lines):
            draw.text((60, y + gap * i), f"Text in a short line {i}", fill=0)
        images.append(im)
    assert kormo._scroll_moved(*images) is True
    assert kormo._scroll_moved(*reversed(images)) is True


def run_brain(p, tmp_path, frames, reject=False, precheck=None):
    """실제 loop와 send_actions를 거쳐 종료한다. 앱 응답과 화면만 흉내 낸다."""
    wheels = []

    async def run():
        brain = Brain(lambda: p, Limits(max_calls=len(frames)))
        shots = iter(enumerate(frames, 1))

        async def settled(_):
            seq, (ctx, box) = next(shots)
            if ctx.get("new_screen"):
                await brain.on_mac({"type": "screen", "w": 1000, "h": 600})
            fr = {**frame(seq=seq, box=box), **ctx, "type": "frame"}
            await brain.on_mac(fr)
            return fr

        async def capture(*args):
            if precheck and brain.frame["seq"] in precheck:
                ctx = precheck[brain.frame["seq"]]
                return None if ctx is None else {**frame(seq=100), **ctx}
            return brain.frame

        async def send(msg):
            if msg["type"] == "actions":
                for it in msg["items"]:
                    if it["op"] == "scroll":
                        wheels.append((msg["frame_seq"], it["dir"], it["px"], it["x"], it["y"]))
                    failed = reject and it["op"] == "scroll"
                    await brain.on_mac({"type": "result", "id": it["id"], "ok": not failed,
                                        "error": "blocked" if failed else ""})

        brain.mac = SimpleNamespace(send=send)
        brain.settled_frame, brain.capture_after = settled, capture
        log = RunLog("loop", tmp_path)
        try:
            ok, _, error = await brain.loop(Task("loop", "read", "text", log), p)
            assert ok, error
        finally:
            log.close()

    asyncio.run(run())
    return wheels


FIRST = (1, "down", 200, 250, 200)
CHANGE = (125, 80, 341, 281)


@pytest.mark.parametrize("last,box,reject", [
    (A, None, False), (B, None, False), (B, CHANGE, False), (A, CHANGE, True),
    ({**A, "new_screen": True}, CHANGE, False), ({**A, "front_id": 42}, CHANGE, False),
    ({**A, "display_id": "D2"}, CHANGE, False), (A, (125, 80, 275, 120), False),
])
def test_no_reverse_for_still_uncertain_or_rejected_scroll(planner, tmp_path, last, box, reject):
    p = planner(DOWN, DONE)
    assert run_brain(p, tmp_path, [(A, None), (last, box)], reject) == [FIRST]
    if reject:
        assert feedback(p) == "Failed: `scroll` execution failed: blocked"
    elif last == A:
        assert_still(feedback(p))
    else:
        assert feedback(p) == EXECUTED


def test_restore_only_confirmed_distance_before_stall(planner, tmp_path):
    p = planner(DOWN, DOWN, DONE)
    wheels = run_brain(p, tmp_path, [(A, None), (A, CHANGE), (A, CHANGE)])
    assert wheels == [FIRST, (2, "down", 200, 250, 200), (3, "up", 250, 250, 200)]
    assert_still(feedback(p))


@pytest.mark.parametrize("new", [B, {**A, "front_id": 43}, {**A, "new_screen": True}, WEB])
def test_switch_after_confirmed_movement_cancels_old_restore(planner, tmp_path, new):
    p = planner(DOWN, call_text("wait", seconds=1), DONE)
    assert run_brain(p, tmp_path, [(A, None), (A, CHANGE), (new, CHANGE)]) == [FIRST]


def test_restore_at_hover_point_with_signed_net(planner, tmp_path):
    p = planner(HOVER, DOWN, SCROLL, DONE)
    shots = [(WEB, (180, y, 300, y + 6)) for y in (180, 180, 160, 180)]
    assert run_brain(p, tmp_path, shots) == [
        (2, "down", 200, 140, 110), (3, "up", 300, 140, 110), (4, "down", 125, 140, 110)]


@pytest.mark.parametrize("fresh", [B, None, {**A, "display_id": "D2"}])
def test_late_switch_or_missing_frame_cancels_only_restore(planner, tmp_path, fresh):
    p = planner(DOWN, DONE)
    assert run_brain(p, tmp_path, [(A, None), (A, CHANGE)], precheck={2: fresh}) == [FIRST]


def test_late_switch_discards_wheel_at_old_hover_and_replans(planner, tmp_path):
    p = planner(HOVER, DOWN, DOWN, DONE)
    frames = [(A, None), (A, None), (B, None), (B, None)]
    assert run_brain(p, tmp_path, frames, precheck={2: B}) == [(3, "down", 200, 750, 250)]


def test_change_while_planning_is_not_attributed_to_scroll(planner, tmp_path):
    p = planner(DOWN, DONE)
    before = {**frame(box=CHANGE), **A}
    assert run_brain(p, tmp_path, [(A, None), (A, CHANGE)], precheck={1: before}) == [FIRST]
    assert_still(feedback(p))


def test_uncertain_thin_change_gives_no_warning_or_reverse(planner, tmp_path):
    p = planner(DOWN, DONE)
    assert run_brain(p, tmp_path, [(A, None), (A, (120, 100, 320, 102))]) == [FIRST]
    assert feedback(p) == EXECUTED and p.confirmed_scroll is None


def test_tab_switch_does_not_restore_previous_tab(planner, tmp_path):
    p = planner(DOWN, DONE)
    assert run_brain(p, tmp_path, [(TAB1, None), (TAB2, CHANGE)]) == [(1, "down", 200, 300, 200)]
    assert feedback(p) == EXECUTED
