"""TASK_namecheck: 브레인이 browser 를 플래너로 넘기고(caps browser_info 일 때만), 기록에는 주소·탭 제목을 남기지 않는다."""
import asyncio
import base64
import io
import json
import time

from hejo.protocol import clean_item
from hejo.runlog import RunLog
from hejo.server import Brain

from test_speech_live import L, Voice, _control, _mac, _read_until, _send

def _jpeg():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (100, 60), "white").save(b, "JPEG")
    return base64.b64encode(b.getvalue()).decode()


JPEG = _jpeg()
BROWSER = {"front": True, "rect": [0, 60, 1000, 540], "url": "https://example.com/secret?q=1",
           "tabs": [{"title": "비밀 제목", "active": True}, {"title": "다른 탭", "active": False}]}


class BPlanner:
    made = []

    def __init__(self, **kw):
        self.calls, self.closed = [], False
        BPlanner.made.append(self)

    def set_browser(self, info):
        self.calls.append(("set_browser", (info or {}).get("url")))

    def prefetch(self, frame):
        self.calls.append(("prefetch", (frame or {}).get("seq")))

    def prepare(self, text, frame):
        self.calls.append(("prepare", text))

    def drop_prepared(self):
        self.calls.append(("drop",))

    def plan(self, text, path, w, h, history, ctx=None):
        self.calls.append(("plan", (ctx or {}).get("browser", {}).get("url")))
        raise RuntimeError("시험: 여기까지")

    def close(self):
        self.closed = True


def _factory(wants):
    def make(**kw):
        return BPlanner(**kw)
    make.wants_browser = wants
    return make


def _run(coro_fn, factory, voice):
    BPlanner.made = []

    async def go():
        brain = Brain(factory, L(), voice)
        brain.talk_down = lambda: "warm"
        await brain.start()
        try:
            return await coro_fn(brain)
        finally:
            await brain.close()
    return asyncio.run(go())


def test_caps_browser_info_only_when_planner_wants():
    async def a(brain):
        _, w, first = await _mac()
        w.close()
        return first
    assert _run(a, _factory(True), Voice({}))["caps"] == ["talk_down", "audio_partial", "type_open", "browser_info"]
    assert "browser_info" not in _run(a, _factory(False), Voice({}))["caps"]
    assert "browser_info" not in _run(a, lambda **kw: BPlanner(), Voice({}))["caps"]   # 표시 없는 플래너(ChatGPT 모드)


def test_browser_goes_to_planner_before_prefetch_prepare_and_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("HEJO_RUNS", str(tmp_path))
    v = Voice({"/p1.wav": "오시는 길 눌러 줘"})

    async def go(brain):
        mr, mw, _ = await _mac()
        cr, cw = await _control()
        await _send(mw, {"type": "frame", "seq": 3, "w": 1000, "h": 600, "jpeg_b64": "", "browser": BROWSER},
                    {"type": "talk_down"}, {"type": "audio_partial", "path": "/p1.wav", "ms": 900, "seq": 1})
        await _read_until(mr, "hearing")
        await asyncio.sleep(0.05)
        await _send(mw, {"type": "audio", "path": "/full.wav", "ms": 1300, "partial_seq": 1, "tail_silent": True})
        await _read_until(cr, "accepted")

        async def answer_captures():   # 앱처럼 capture 마다 새 프레임(browser 붙음)을 보낸다
            seq = 10
            while True:
                m = await _read_until(mr, "capture", timeout=10)
                seq += 1
                await _send(mw, {"type": "frame", "seq": seq, "t": time.time(), "w": 1000, "h": 600,
                                 "jpeg_b64": JPEG, "browser": BROWSER})
        ans = asyncio.ensure_future(answer_captures())
        await _read_until(cr, "finish", timeout=5)
        ans.cancel()
        mw.close(); cw.close()

    _run(go, _factory(True), v)
    p = BPlanner.made[0]
    names = [c[0] for c in p.calls]
    assert names.index("set_browser") < names.index("prefetch")
    i = names.index("prepare")
    assert names[i - 1] == "set_browser"
    assert ("plan", BROWSER["url"]) in p.calls and names[names.index("plan") - 1] == "set_browser"
    # 기록 파일에 주소·탭 제목이 없다
    text = "".join(f.read_text(encoding="utf-8") for f in tmp_path.rglob("*.jsonl"))
    assert "example.com" not in text and "비밀 제목" not in text


def test_runlog_drops_url_and_titles(tmp_path):
    log = RunLog("t1", root=tmp_path)
    log.event("in", {"type": "frame", "seq": 1, "browser": BROWSER})
    log.close()
    rec = json.loads((tmp_path / "t1" / "events.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert rec["browser"] == {"front": True, "rect": [0, 60, 1000, 540], "tabs": 2}


def test_clean_item_keeps_expect_name_for_click_only():
    c = clean_item({"op": "click", "x": 10, "y": 20, "expect_name": "  오시는\n길  "}, 100, 100)
    assert c["expect_name"] == "오시는 길"
    assert "expect_name" not in clean_item({"op": "click", "x": 1, "y": 1, "expect_name": "   "}, 100, 100)
    assert "expect_name" not in clean_item({"op": "click", "x": 1, "y": 1, "expect_name": 3}, 100, 100)
    assert len(clean_item({"op": "click", "x": 1, "y": 1, "expect_name": "가" * 200}, 100, 100)["expect_name"]) == 80
    assert "expect_name" not in clean_item({"op": "move", "x": 1, "y": 1, "expect_name": "a"}, 100, 100)
