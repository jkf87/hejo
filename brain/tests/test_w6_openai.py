"""W6: OpenAI 호환 로컬 백엔드(backend="openai"). 가짜 HTTP 서버로만 시험한다."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hejo import codex_client as cc
from hejo.planner import SCHEMA, SYSTEM, CodexPlanner


class _Srv:
    def __init__(self, replies, delay=0.0):
        self.replies, self.delay, self.bodies = list(replies), delay, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers["Content-Length"])
                outer.bodies.append(json.loads(self.rfile.read(n)))
                time.sleep(outer.delay)
                text = outer.replies.pop(0) if outer.replies else "{}"
                out = json.dumps({"choices": [{"message": {"content": text}}],
                                  "usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"

    def close(self):
        self.httpd.shutdown()


GOOD = json.dumps({"note": "n", "memo": "m", "items": [
    {"op": "click", "label": "AC", "keys": None, "text": None, "key": None, "x": 500, "y": 500,
     "button": "left", "count": 1, "dir": None, "px": None, "ok": None, "answer": None}]})


@pytest.fixture
def img(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    q = tmp_path / "b.png"
    q.write_bytes(b"\x89PNGfake")
    return str(p), str(q)


def test_refuses_remote_by_default(monkeypatch):
    monkeypatch.delenv("HEJO_ALLOW_REMOTE", raising=False)
    with pytest.raises(cc.CodexError, match="non-local"):
        cc.OpenAIClient(SYSTEM, SCHEMA, base_url="http://192.0.2.5:8080/v1")
    monkeypatch.setenv("HEJO_ALLOW_REMOTE", "1")
    assert cc.OpenAIClient(SYSTEM, SCHEMA, base_url="http://192.0.2.5:8080/v1").base_url.endswith("/v1")


def test_env_settings_and_images(monkeypatch, img):
    s = _Srv([GOOD])
    try:
        monkeypatch.setenv("HEJO_BASE_URL", s.url)
        monkeypatch.setenv("HEJO_MODEL", "UI-Mate-9B")
        c = cc.make_client(SYSTEM, SCHEMA, backend="openai")
        assert c.backend == "openai" and c.coord == "norm999"
        r = c.ask("do it", list(img))
        body = s.bodies[0]
        assert body["model"] == "UI-Mate-9B"
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["schema"] == SCHEMA
        parts = body["messages"][1]["content"]
        assert [p["type"] for p in parts] == ["image_url", "image_url", "text"]
        assert parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
        assert "0-999 scale" in body["messages"][0]["content"]
        assert r.data["items"][0]["op"] == "click" and r.tokens["input"] == 100
    finally:
        s.close()


def test_retry_once_on_bad_json(monkeypatch, img):
    s = _Srv(["sure! here you go: {not json", "```json\n" + GOOD + "\n```"])
    try:
        c = cc.OpenAIClient(SYSTEM, SCHEMA, base_url=s.url, model="x")
        r = c.ask("p", [img[0]])
        assert r.data is not None and len(s.bodies) == 2
        assert s.bodies[1]["messages"][-1]["role"] == "user"
        assert "not one valid JSON" in s.bodies[1]["messages"][-1]["content"]
    finally:
        s.close()
    s = _Srv(["nope", "still nope", GOOD])
    try:
        c = cc.OpenAIClient(SYSTEM, SCHEMA, base_url=s.url, model="x")
        r = c.ask("p", [img[0]])
        assert r.data is None and len(s.bodies) == 2  # 두 번까지만
    finally:
        s.close()


def test_timeout(img):
    s = _Srv([GOOD], delay=2.0)
    try:
        c = cc.OpenAIClient(SYSTEM, SCHEMA, base_url=s.url, model="x", timeout=0.5)
        with pytest.raises(cc.CodexError, match="timeout"):
            c.ask("p", [img[0]])
    finally:
        s.close()


def test_unreachable():
    c = cc.OpenAIClient(SYSTEM, SCHEMA, base_url="http://127.0.0.1:9/v1", model="x", timeout=2)
    with pytest.raises(cc.CodexError, match="unreachable"):
        c.ask("p", [])


@pytest.mark.parametrize("model,coord,exp", [
    ("ui-mate-9b", "norm999", (528, 297)), ("Fara1.5-9B", "norm1000", (528, 297)),
    ("qwen3.5-9b", "norm1000", (528, 297)), ("some-pixel-model", "pixel", (500, 500)),
])
def test_coords_per_model(monkeypatch, img, model, coord, exp):
    monkeypatch.delenv("HEJO_COORD", raising=False)
    s = _Srv([GOOD])
    try:
        monkeypatch.setenv("HEJO_BASE_URL", s.url)
        monkeypatch.setenv("HEJO_MODEL", model)
        p = CodexPlanner(backend="openai")
        assert p.client.coord == coord
        items, labels, note, tokens, ms, memo = p.plan("t", img[0], 1056, 594, [])
        x, y = items[0]["x"], items[0]["y"]
        assert abs(x - exp[0]) <= 1 and abs(y - exp[1]) <= 1
        assert memo == "m"
    finally:
        s.close()


def test_coord_env_override(monkeypatch):
    monkeypatch.setenv("HEJO_COORD", "pixel")
    assert cc.model_profile("ui-mate-9b")["coord"] == "pixel"
    monkeypatch.setenv("HEJO_THINK", "1")
    assert cc.model_profile("qwen3.5")["think"] is True


def test_codex_path_unchanged(monkeypatch):
    """backend 를 안 주면 app-server(TASK_speed 1단계). exec 는 고르면 그대로. Codex 쪽 SYSTEM 은 픽셀 좌표 그대로."""
    monkeypatch.delenv("HEJO_BACKEND", raising=False)
    started = []
    monkeypatch.setattr(cc.AppServerClient, "__init__", lambda self, *a, **k: started.append(1))
    c = cc.make_client(SYSTEM, SCHEMA)
    assert isinstance(c, cc.AppServerClient) and started
    c = cc.make_client(SYSTEM, SCHEMA, backend="exec")
    assert isinstance(c, cc.ExecClient)
    assert "x,y are screenshot pixels." in SYSTEM
    assert not hasattr(c, "to_pixels")


def test_extract_json_with_think():
    t = "<think>{maybe}</think>\nHere: " + GOOD + " trailing"
    assert cc._extract_json(t)["items"][0]["op"] == "click"
