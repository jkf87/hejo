"""KormoPlanner(TASK_kormolive): 가짜 llama-server 로 미리 읽기 적중·글 다름·화면 다름·취소·서버 끊김, 도구 바꾸기, 좌표 되돌리기."""
from __future__ import annotations

import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from hejo import kormo
from hejo.kormo import KormoPlanner, ONLY_BROWSER, tool_to_items
from hejo.planner import Step

MARK = "<__media_TEST__>"
NAMES = ["click", "double_click", "right_click", "hover", "focus", "drag", "type", "clear", "hotkey", "scroll", "wait",
         "goto", "go_back", "go_forward", "new_tab", "switch_tab", "close_tab", "upload", "finished", "fail", "EXIT", "unknown"]
STR = {"text", "url", "answer", "path"}
REQ = {"click": ["x", "y"], "double_click": ["x", "y"], "right_click": ["x", "y"], "hover": ["x", "y"], "focus": ["x", "y"],
       "drag": ["x", "y", "x2", "y2"], "type": ["text"], "hotkey": ["keys"], "scroll": ["scroll_dy"], "wait": ["seconds"],
       "goto": ["url"], "switch_tab": ["index"], "upload": ["path"]}


def _tools():
    out = []
    for n in NAMES:
        req = REQ.get(n, [])
        props = {k: {"type": "string" if k in STR else "integer"} for k in req + (["answer"] if n == "finished" else [])}
        out.append({"type": "function", "function": {"name": n, "parameters": {"type": "object", "properties": props, "required": req}}})
    return out


ASSETS = ("SYSTEM", _tools())


def call_text(name, **a):
    ps = "".join(f"<parameter={k}>\n{v if isinstance(v, str) else json.dumps(v)}\n</parameter>\n" for k, v in a.items())
    return f"<think>\nok\n</think>\n\n<tool_call>\n<function={name}>\n{ps}</function>\n</tool_call>"


class Fake:
    """가짜 llama-server. replies: 차례로 돌려줄 글. delay: 생성 시간(초, 흘려 받기 중 끊기면 멈춤)."""

    def __init__(self):
        self.reqs, self.replies, self.delay, self.cancelled = [], [], 0.0, 0
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                self._send({"media_marker": MARK})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/apply-template":
                    p = "".join(f"<|{m['role']}|>{m['content']}<|end|>" for m in body["messages"]) + "<|assistant|><think>\n"
                    return self._send({"prompt": p})
                fake.reqs.append(body)
                if body["n_predict"] == 0:
                    return self._send({"content": "", "timings": {"prompt_n": 100}})
                text = fake.replies.pop(0) if fake.replies else call_text("wait", seconds=1)
                if not body.get("stream"):
                    return self._send({"content": text, "timings": {"prompt_n": 10, "predicted_n": 5}})
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                try:
                    steps = 10
                    for i in range(steps):
                        time.sleep(fake.delay / steps)
                        chunk = text[i * len(text) // steps:(i + 1) * len(text) // steps]
                        self.wfile.write(f"data: {json.dumps({'content': chunk})}\n\n".encode()); self.wfile.flush()
                    self.wfile.write(f"data: {json.dumps({'content': '', 'stop': True, 'timings': {'prompt_n': 10, 'predicted_n': 5}})}\n\n".encode())
                    self.wfile.flush()
                except OSError:
                    fake.cancelled += 1

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()

    def completions(self, stream=None):
        return [r for r in self.reqs if r["n_predict"] != 0 and (stream is None or bool(r.get("stream")) == stream)]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("HEJO_KORMO_CHAT", "0")   # 가짜 서버는 펼친 글(/completion) 길을 본다. 채팅 길은 따로 시험
    kormo._LIVE.clear()
    f = Fake()
    yield f
    f.close()
    kormo._LIVE.clear()


BROWSER = {"rect": [100, 50, 800, 400], "url": "https://ko.wikipedia.org/", "tabs": [{"url": "https://ko.wikipedia.org/", "active": True}]}


def frame(color=(200, 200, 200), seq=None, box=None):
    im = Image.new("RGB", (1000, 600), color)
    if box:
        im.paste((0, 0, 0), box)
    b = io.BytesIO(); im.save(b, "JPEG")
    import base64
    d = {"jpeg_b64": base64.b64encode(b.getvalue()).decode(), "w": 1000, "h": 600}
    if seq is not None:
        d["seq"] = seq
    return d


def mk(fake, live="na2"):   # 미리 읽기 시험은 na2 로(기본값은 ga)
    p = KormoPlanner(base_url=f"http://127.0.0.1:{fake.port}/v1", live=live, assets=ASSETS)
    p.set_browser(BROWSER)
    return p


def test_coordinates_back_to_frame():
    # 웹 자리 [100,50,800,400] 의 0~1000 가운데(500,500) → 프레임 (500, 250)
    items, why = tool_to_items("click", {"x": 500, "y": 500}, {"size": (800, 400), "origin": (100, 50), "os": "mac"})
    assert why is None and items == [{"op": "click", "x": 500, "y": 250, "button": "left", "count": 1}]
    items, _ = tool_to_items("click", {"x": 0, "y": 1000}, {"size": (800, 400), "origin": (100, 50), "os": "mac"})
    assert (items[0]["x"], items[0]["y"]) == (100, 450)


@pytest.mark.parametrize("name,a,os_name,want", [
    ("goto", {"url": "https://a.kr/"}, "mac", [{"op": "hotkey", "keys": ["cmd", "l"]}, {"op": "text", "text": "https://a.kr/"}, {"op": "press", "key": "enter"}]),
    ("goto", {"url": "https://a.kr/"}, "windows", [{"op": "hotkey", "keys": ["ctrl", "l"]}, {"op": "text", "text": "https://a.kr/"}, {"op": "press", "key": "enter"}]),
    ("hotkey", {"keys": ["Control", "a"]}, "mac", [{"op": "hotkey", "keys": ["cmd", "a"]}]),
    ("hotkey", {"keys": ["Control", "a"]}, "windows", [{"op": "hotkey", "keys": ["ctrl", "a"]}]),
    ("hotkey", {"keys": ["Enter"]}, "mac", [{"op": "press", "key": "enter"}]),
    ("hotkey", {"keys": ["ArrowDown"]}, "mac", [{"op": "press", "key": "down"}]),
    ("clear", {}, "mac", [{"op": "hotkey", "keys": ["cmd", "a"]}, {"op": "press", "key": "backspace"}]),
    ("type", {"text": "대전"}, "mac", [{"op": "text", "text": "대전"}]),
    ("hover", {"x": 500, "y": 500}, "mac", [{"op": "move", "x": 500, "y": 250}]),
    ("focus", {"x": 500, "y": 500}, "mac", [{"op": "click", "x": 500, "y": 250, "button": "left", "count": 1}]),
    ("double_click", {"x": 500, "y": 500}, "mac", [{"op": "click", "x": 500, "y": 250, "button": "left", "count": 2}]),
    ("right_click", {"x": 500, "y": 500}, "mac", [{"op": "click", "x": 500, "y": 250, "button": "right", "count": 1}]),
    ("drag", {"x": 0, "y": 0, "x2": 1000, "y2": 1000}, "mac", [{"op": "drag", "x": 100, "y": 50, "x2": 900, "y2": 450}]),
    ("scroll", {"scroll_dy": -300}, "mac", [{"op": "scroll", "x": 500, "y": 250, "dir": "up", "px": 300}]),
    ("wait", {"seconds": 2}, "mac", [{"op": "inspect"}]),
    ("go_back", {}, "mac", [{"op": "hotkey", "keys": ["cmd", "["]}]),
    ("go_forward", {}, "windows", [{"op": "hotkey", "keys": ["alt", "right"]}]),
    ("new_tab", {}, "mac", [{"op": "hotkey", "keys": ["cmd", "t"]}]),
    ("close_tab", {}, "mac", [{"op": "hotkey", "keys": ["cmd", "w"]}]),
    ("switch_tab", {"index": 2}, "mac", [{"op": "hotkey", "keys": ["cmd", "3"]}]),
    ("finished", {"answer": "539.3"}, "mac", [{"op": "stop", "ok": True, "answer": "539.3"}]),
    ("fail", {}, "mac", [{"op": "stop", "ok": False, "answer": ""}]),
    ("EXIT", {}, "mac", [{"op": "stop", "ok": False, "answer": ""}]),
])
def test_tool_table(name, a, os_name, want):
    items, why = tool_to_items(name, a, {"size": (800, 400), "origin": (100, 50), "os": os_name})
    assert why is None and items == want


@pytest.mark.parametrize("name,a", [("upload", {"path": "/x"}), ("switch_tab", {"index": 9}), ("scroll", {"scroll_dy": 0, "scroll_dx": 50}), ("unknown", {})])
def test_tool_table_refuses(name, a):
    items, why = tool_to_items(name, a, {"size": (800, 400), "origin": (100, 50), "os": "mac"})
    assert items is None and why


def test_plan_crops_web_area_and_maps_click(fake):
    p = mk(fake)
    fake.replies = [call_text("click", x=500, y=500)]
    items, labels, note, tokens, ms, memo = p.plan("대전 면적", frame(), 1000, 600, [])
    assert items == [{"op": "click", "x": 500, "y": 250, "button": "left", "count": 1}]
    body = fake.completions()[0]
    img = Image.open(io.BytesIO(__import__("base64").b64decode(body["prompt"]["multimodal_data"][0])))
    assert img.size == (800, 400)                      # 웹 내용 자리만
    assert "screen size: 800 x 400" in body["prompt"]["prompt_string"]
    assert body["prompt"]["prompt_string"].count(MARK) == 1


def test_first_message_order(fake):
    na = mk(fake, "na2")
    fake.replies = [call_text("wait", seconds=1)]
    na.plan("대전 면적", frame(), 1000, 600, [])
    s = fake.completions()[-1]["prompt"]["prompt_string"]
    assert s.index(MARK) < s.index("<user_request>\n대전 면적")
    ga = mk(fake, "ga")
    fake.replies = [call_text("wait", seconds=1)]
    ga.plan("대전 면적", frame(), 1000, 600, [])
    s = fake.completions()[-1]["prompt"]["prompt_string"]
    assert s.index("<user_request>\n대전 면적") < s.index(MARK)


def test_prefetch_then_plan_reuses_prefix(fake):
    p = mk(fake)
    f = frame(seq=7)
    p.prefetch(f)
    time.sleep(0.3)
    pre = [r for r in fake.reqs if r["n_predict"] == 0]
    assert len(pre) == 1 and pre[0]["prompt"]["prompt_string"].endswith(MARK)
    fake.replies = [call_text("click", x=10, y=10)]
    items, *_ = p.plan("대전 면적", frame(seq=7), 1000, 600, [])
    main = fake.completions()[-1]["prompt"]
    assert main["prompt_string"].startswith(pre[0]["prompt"]["prompt_string"])   # 앞부분이 그대로 이어진다
    assert main["multimodal_data"] == pre[0]["prompt"]["multimodal_data"]
    assert p.stats["pre_hit"] == 1 and items[0]["op"] == "click"


def test_prepare_hit_uses_spec_result(fake):
    p = mk(fake)
    fake.delay = 0.3
    fake.replies = [call_text("click", x=500, y=500)]
    p.prefetch(frame(seq=1))
    p.prepare("대전  면적", frame(seq=1))
    items, *_ = p.plan("대전 면적", frame(seq=2), 1000, 600, [])   # 번호는 달라도 그림이 같다
    assert p.stats["hit"] == 1 and len(fake.completions()) == 1
    assert items[0]["x"] == 500


def test_prepare_text_differs(fake):
    p = mk(fake)
    fake.delay = 1.0
    fake.replies = [call_text("click", x=1, y=1), call_text("click", x=999, y=999)]
    p.prepare("대전 면적", frame(seq=1))
    time.sleep(0.2)
    items, *_ = p.plan("대전 면적 말고 인구", frame(seq=1), 1000, 600, [])
    assert p.stats["miss_text"] == 1
    assert len(fake.completions()) == 2 and "인구" in fake.completions()[-1]["prompt"]["prompt_string"]
    assert items[0]["x"] == 899
    time.sleep(0.3)
    assert fake.cancelled == 1                          # 앞 판단은 끊었다


def test_prepare_frame_differs(fake):
    p = mk(fake)
    fake.replies = [call_text("click", x=1, y=1), call_text("click", x=2, y=2)]
    p.prepare("대전 면적", frame(seq=1))
    items, *_ = p.plan("대전 면적", frame(seq=2, box=(100, 50, 700, 400)), 1000, 600, [])
    assert p.stats["miss_frame"] == 1 and len(fake.completions()) == 2


def test_drop_prepared_cancels(fake):
    p = mk(fake)
    fake.delay = 1.0
    fake.replies = [call_text("click", x=1, y=1), call_text("click", x=3, y=3)]
    p.prepare("대전 면적", frame(seq=1))
    time.sleep(0.2)
    p.drop_prepared()
    time.sleep(0.3)
    assert p.stats["dropped"] == 1 and fake.cancelled == 1
    fake.delay = 0
    p.plan("대전 면적", frame(seq=1), 1000, 600, [])
    assert p.stats["hit"] == 0 and len(fake.completions()) == 2


def test_shared_between_planner_objects(fake):
    # 브레인은 과제마다 플래너를 새로 만든다: 키 누를 때 쓴 객체의 미리 하기를 새 객체가 받는다
    a = mk(fake)
    fake.replies = [call_text("click", x=500, y=500)]
    a.prepare("대전 면적", frame(seq=1))
    b = mk(fake)
    b.plan("대전 면적", frame(seq=1), 1000, 600, [])
    assert b.stats["hit"] == 1 and len(fake.completions()) == 1


def test_server_down():
    kormo._LIVE.clear()
    p = KormoPlanner(base_url="http://127.0.0.1:9/v1", assets=ASSETS)
    p.set_browser(BROWSER)
    p.prefetch(frame())                    # 오류를 던지지 않는다
    p.prepare("대전 면적", frame())
    with pytest.raises(RuntimeError):
        p.plan("대전 면적", frame(), 1000, 600, [])
    kormo._LIVE.clear()


def test_no_browser_stops_without_clicking(fake):
    p = mk(fake)
    p.set_browser(None)
    items, *_ = p.plan("메모 앱 열어", frame(), 1000, 600, [])
    assert items == [{"op": "stop", "ok": False, "answer": ONLY_BROWSER}] and not fake.completions()
    items, *_ = p.plan("x", frame(), 1000, 600, [], ctx={"browser": {**BROWSER, "front": False}})
    assert items[0]["answer"] == ONLY_BROWSER


def test_browser_unread_differs_from_only_browser(fake, monkeypatch):
    """FIX_winlive_1: 브라우저는 앞에 있는데 앱이 시간 안에 못 읽음 → 「브라우저 일만」과 다른 말로 끝낸다."""
    from hejo.kormo import BROWSER_UNREAD
    kormo_waits(monkeypatch)
    p = mk(fake); ctx = {"browser": {"front": True, "error": "timeout"}}; hist = []
    for _ in range(2):      # 두 번은 기다렸다 다시 본다
        items, *_ = p.plan("대전 면적", frame(), 1000, 600, hist, ctx=ctx)
        assert items == [{"op": "inspect"}]
        hist.append(Step(items, [{"ok": True}]))
    items, *_ = p.plan("대전 면적", frame(), 1000, 600, hist, ctx=ctx)
    assert items == [{"op": "stop", "ok": False, "answer": BROWSER_UNREAD}] and not fake.completions()


def kormo_waits(monkeypatch):
    monkeypatch.setattr(kormo, "PAGE_WAITS", (0, 0))


@pytest.mark.parametrize("result,want", [({"ok": True}, "Succeed: `goto`"), ({"ok": False, "error": "expired"}, "Failed: `goto`")])
def test_page_loading_after_goto_waits_and_keeps_feedback(fake, monkeypatch, result, want):
    """윈도우에서 유튜브로 옮긴 직후 rect 가 비어 「브라우저 일만」으로 끝났다. 기다렸다 이어 가고, 앞 동작의 결과도 잃지 않는다."""
    kormo_waits(monkeypatch)
    p = mk(fake)
    fake.replies = [call_text("goto", url="https://youtube.com"), call_text("finished", answer="ok")]
    items, *_ = p.plan("유튜브 열어 줘", frame(), 1000, 600, [])
    hist = [Step(items, [dict(result) for _ in items])]
    loading = {"front": True, "rect": None, "url": "https://youtube.com", "tabs": [{"title": "", "url": "https://youtube.com", "active": True}]}
    items, *_ = p.plan("유튜브 열어 줘", frame(), 1000, 600, hist, ctx={"browser": loading})
    assert items == [{"op": "inspect"}] and len(fake.completions()) == 1
    hist.append(Step(items, [{"ok": True}]))
    items, *_ = p.plan("유튜브 열어 줘", frame(), 1000, 600, hist, ctx={"browser": {**BROWSER, "url": "https://youtube.com"}})
    assert items[0]["op"] == "stop" and items[0]["ok"] is True
    body = fake.completions()[-1]
    assert want in json.dumps(body, ensure_ascii=False)
    assert p._waits == 0 and p._held is None


def test_not_browser_still_stops_at_once(fake):
    p = mk(fake)
    items, *_ = p.plan("계산기", frame(), 1000, 600, [], ctx={"browser": {"front": False}})
    assert items[0]["op"] == "stop" and items[0]["answer"] == kormo.ONLY_BROWSER


def test_unmappable_tool_returns_failure_and_asks_again(fake):
    p = mk(fake)
    fake.replies = [call_text("upload", path="/tmp/a"), call_text("click", x=500, y=500)]
    items, *_ = p.plan("파일 올려", frame(), 1000, 600, [])
    assert items[0]["op"] == "click"
    second = fake.completions()[-1]["prompt"]["prompt_string"]
    assert "Failed: `upload` execution failed" in second and second.count(MARK) == 1


def test_history_feedback_and_single_image(fake):
    p = mk(fake)
    fake.replies = [call_text("click", x=500, y=500), call_text("finished", answer="539.3")]
    items, *_ = p.plan("대전 면적", frame(), 1000, 600, [])
    st = Step(items, [{"ok": True}])
    p.set_browser({**BROWSER, "url": "https://ko.wikipedia.org/wiki/대전광역시"})
    items, *_ = p.plan("대전 면적", frame(), 1000, 600, [st])
    s = fake.completions()[-1]["prompt"]["prompt_string"]
    assert "Succeed: `click` at (500, 500) executed. Page navigated to https://ko.wikipedia.org/wiki/대전광역시." in s
    assert s.count(MARK) == 1 and items == [{"op": "stop", "ok": True, "answer": "539.3"}]


def test_default_live_mode(monkeypatch):
    from hejo import kormo as k
    monkeypatch.setattr(k, "load_assets", lambda d=None: ASSETS)
    monkeypatch.setenv("HEJO_PLANNER", "kormo")
    p = k.KormoPlanner()
    assert p.live == "ga"


def test_ga_default_prepare_hit_and_no_prefetch(fake):
    p = KormoPlanner(base_url=f"http://127.0.0.1:{fake.port}/v1", assets=ASSETS)
    p.set_browser(BROWSER)
    p.prefetch(frame(seq=1))            # ga 에서는 그림을 먼저 읽히지 않는다(순서가 바뀌므로)
    time.sleep(0.2)
    assert not fake.reqs
    fake.replies = [call_text("click", x=500, y=500)]
    p.prepare("대전 면적", frame(seq=1))
    items, *_ = p.plan("대전 면적", frame(seq=1), 1000, 600, [])
    s = fake.completions()[0]["prompt"]["prompt_string"]
    assert p.stats["hit"] == 1 and len(fake.completions()) == 1
    assert s.index("<user_request>") < s.index(MARK) and items[0]["x"] == 500


def test_click_carries_expect_name_and_mismatch_feedback(fake):
    """생각에 적은 대상 이름이 클릭에 붙고, 앱이 「다른 것」이라고 하면 누르지 않았다는 글이 모델에 간다."""
    p = mk(fake)
    think = 'I need the directions page. My plan:\n1. Click “오시는길.”\n2. Read the address.\n</think>\n\n'
    body = call_text("click", x=500, y=500).split("</think>")[-1].lstrip()
    fake.replies = [think + body, call_text("finished", answer="x")]
    items, *_ = p.plan("주소 찾아 줘", frame(), 1000, 600, [])
    assert items[0]["expect_name"] == "오시는길"
    st = Step(items, [{"ok": False, "error": "name_mismatch", "found_name": "관람 정보", "expect_name": "오시는길"}])
    p.plan("주소 찾아 줘", frame(), 1000, 600, [st])
    s = fake.completions()[-1]["prompt"]["prompt_string"]
    assert "Nothing was clicked" in s and "관람 정보" in s and "Succeed: `click`" not in s


def test_bundled_assets_are_the_upstream_files(monkeypatch):
    """묶어 넣은 지시문·도구 목록이 모델 배포본 그대로인지(줄 끝 바뀜 포함), 환경 변수 없이도 읽히는지."""
    import hashlib
    monkeypatch.delenv("HEJO_KORMO_ASSETS", raising=False)
    d = kormo._assets_dir()
    want = {'system_prompt.md': '5f21d99f4aaded924492fd13a6f5516be864946deb6b896a2a39ea8206443a3d', 'tools.json': '1ebff2c55d0454c3b5093eb4da09a5bdaf8d1346e05fe0e2cfa7709e9e7ab699'}
    for name, sha in want.items():
        assert hashlib.sha256((d / name).read_bytes()).hexdigest() == sha, name
    system, tools = kormo.load_assets()
    assert len(tools) == 22 and system


def test_chat_stream_rebuilds_xml():
    # 채팅 주소 흘려 받기: 생각(reasoning_content)과 도구 호출(tool_calls 조각)을 제작자 XML 꼴로 되돌린다
    chunks = [{"choices": [{"delta": {"reasoning_content": "검색 칸"}}]},
              {"choices": [{"delta": {"reasoning_content": "을 누른다"}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "click", "arguments": '{"x": 49'}}]}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '8, "y": 101}'}}]}}],
               "timings": {"prompt_n": 7, "cache_n": 3}}]
    raw = [f"data: {json.dumps(c)}\n".encode() for c in chunks] + [b"data: [DONE]\n"]
    text, tm = kormo._read_chat_stream(raw)
    assert kormo.parse_call(text, {"click": {"properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}) == ("click", {"x": 498, "y": 101})
    assert text.startswith("<think>\n검색 칸을 누른다\n</think>") and tm["cache_n"] == 3


def test_chat_default_for_ga(monkeypatch):
    monkeypatch.delenv("HEJO_KORMO_CHAT", raising=False)
    p = KormoPlanner(base_url="http://127.0.0.1:9/v1", assets=ASSETS)
    b = p._body([{"role": "system", "content": "S"}, {"role": "user", "content": [{"text": "a"}, {"img": "QQ=="}, {"text": "b"}]}])
    assert p.chat and b["messages"][1]["content"][1]["image_url"]["url"].endswith("QQ==") and b["stream"]
    assert not KormoPlanner(base_url="http://127.0.0.1:9/v1", assets=ASSETS, live="na2").chat


# ---------------------------------------------------------------- 같은 자리 헛누르기 고리(TASK_kormoloop)
def _press_loop(p, fake, n, shot, jitter=(0, 0, 0, 0), url=None, text="찾아 줘"):
    """같은 자리를 n 번 누르는 걸음을 이어 돌린다. shot(i): i번째 걸음의 화면. 돌려주는 값: 걸음마다 (items, 그때까지 모델에 간 요청 수)."""
    fake.replies = [call_text("click", x=500 + jitter[i % len(jitter)], y=500 + jitter[(i + 1) % len(jitter)]) for i in range(n)]
    hist, out = [], []
    for i in range(n):
        if url is not None:
            p.set_browser({**BROWSER, "url": url(i)})
        items, *_ = p.plan(text, shot(i), 1000, 600, list(hist))
        out.append((items, len(fake.completions())))
        if items and items[0]["op"] != "stop":
            hist.append(Step(items, [{"ok": True}]))
    return out


NOTICE = "pressed this same spot several times"
BOX_FAR = (860, 520, 900, 540)     # 눌린 자리(잘린 그림 400,200)에서 멀리: 깜박이는 광고·커서 흉내


def test_loop_notice_at_4th_and_stop_at_8th_with_pixel_jitter(fake):
    p = mk(fake)
    shots = [frame(), frame(box=BOX_FAR)]      # 광고가 깜박여도 같은 화면
    out = _press_loop(p, fake, 12, lambda i: shots[i % 2], jitter=(0, 3, -4, 6, 2, -7))   # 몇 픽셀씩 다른 자리
    prompts = [r["prompt"]["prompt_string"] for r in fake.completions()]
    with_notice = [i for i, s in enumerate(prompts) if NOTICE in s]
    # 걸음 1(첫 판단)·2·3·4 의 요청에는 없고, 센 횟수 4 가 된 5번째 요청에만 있다(그 요청의 대화에 이어서 뒤 요청에도 남는 건 대화 기록이라 같은 글)
    assert with_notice and with_notice[0] == 4
    assert NOTICE not in prompts[3]
    assert prompts[4].count(NOTICE) == 1 and prompts[5].count(NOTICE) == 1   # 그 걸음의 관찰 글에만 더하고 대화에 남는다
    # 여덟 번째 누름 뒤(9번째 걸음)에는 모델을 부르지 않고 멈춘다
    assert out[8][0][0]["op"] == "stop" and out[8][0][0]["ok"] is False
    assert out[8][0][0]["answer"] == kormo.LOOP_STOPPED
    assert out[8][1] == out[7][1] == 8


def test_loop_not_triggered_when_screen_changes(fake):
    """체크 상자·수량 단추처럼 같은 자리를 여러 번 눌러도 화면이 바뀌면(누른 자리 둘레) 걸리지 않는다."""
    p = mk(fake)
    near = (470, 230, 530, 270)           # 눌린 자리(잘린 그림 400,200) 바로 옆이 켜졌다 꺼졌다
    out = _press_loop(p, fake, 12, lambda i: frame(box=near if i % 2 else None))
    assert all(it[0]["op"] == "click" for it, _ in out)
    assert not any(NOTICE in r["prompt"]["prompt_string"] for r in fake.completions())
    p2 = mk(fake)
    fake.reqs.clear()
    out = _press_loop(p2, fake, 12, lambda i: frame(color=(40, 40, 40) if i % 2 else (200, 200, 200)))   # 화면 전체가 바뀌는 되풀이
    assert all(it[0]["op"] == "click" for it, _ in out)
    assert not any(NOTICE in r["prompt"]["prompt_string"] for r in fake.completions())


def test_loop_resets_on_url_change(fake):
    p = mk(fake)
    urls = ["https://a.example/"] * 3 + ["https://b.example/"] * 4
    out = _press_loop(p, fake, 7, lambda i: frame(), url=lambda i: urls[i])
    # 주소가 안 바뀌면 5번째 걸음에서 알림. 4번째 걸음에서 주소가 바뀌어 0 으로 돌아가므로 7걸음 안에는 알림이 없다
    assert not any(NOTICE in r["prompt"]["prompt_string"] for r in fake.completions())
    assert all(it[0]["op"] == "click" for it, _ in out)


def test_loop_resets_on_other_action_and_far_spot():
    from PIL import Image
    g = kormo.LoopGuard()
    a = Image.new("L", (400, 200), 120)
    s = kormo._small(a)
    obs = lambda act, **k: g.observe(act, "u", k.get("u", "u"), 1, 1, a, a, s, s)
    assert [obs(("click", (100 + d, 100))) for d in (0, 10, 25)] == [1, 2, 3]
    assert obs(("type", (110, 100))) == 4                  # 치기도 같은 자리면 센다
    assert obs(("click", (100 + 45, 100))) == 1            # 첫 자리에서 30px 밖: 새 줄
    assert obs(("scroll", None)) == 0 and g.n == 0         # 다른 동작은 0
    assert obs(("click", (10, 10))) == 1
    assert obs(("click", (10, 10)), u="other") == 0        # 주소가 바뀌면 0


def test_loop_plain_step_prompt_unchanged(fake, monkeypatch):
    """네 번째 전까지 걸음의 프롬프트는 고리 찾기가 없을 때와 한 글자도 다르지 않다."""
    def run():
        kormo._LIVE.clear(); fake.reqs.clear()
        p = mk(fake)
        _press_loop(p, fake, 4, lambda i: frame())          # 눌림 3번 뒤 4번째 걸음까지(센 횟수 3)
        return [r["prompt"]["prompt_string"] for r in fake.completions()]
    on = run()
    monkeypatch.setattr(kormo.LoopGuard, "observe", lambda self, *a, **k: 0)
    off = run()
    assert on == off and not any(NOTICE in s for s in on)


def test_lora_switch(monkeypatch):
    """HEJO_KORMO_LORA: 기본은 요청에 lora 가 없고, 값을 주면 두 길(채팅·펼친 글) 모두에 들어간다."""
    from hejo import kormo as K
    render = lambda *a, **k: "x<img>"  # noqa: E731
    monkeypatch.delenv("HEJO_KORMO_LORA", raising=False)
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    assert "lora" not in K.KormoPlanner(renderer=render)._body(msgs)
    monkeypatch.setenv("HEJO_KORMO_LORA", "1.0")
    p = K.KormoPlanner(renderer=render)
    assert p._body(msgs)["lora"] == [{"id": 0, "scale": 1.0}]
    monkeypatch.setattr(p, "_render", lambda m: ("a<i>", [], "<i>"))
    p.chat = False
    assert p._body(msgs)["lora"] == p._body(msgs, prefix_only=True)["lora"] == [{"id": 0, "scale": 1.0}]
