"""Holo4 고유 형식(H Company Models API 문서의 function calling 루프)으로 묻는 플래너(로컬 모드).

다음 두 기능은 기본으로 켜져 있다.
- F2 그림 묶어 빼기(HEJO_HOLO_EVICT=batch|plain, 기본 batch)
- F3 되풀이·500 때 한 번 다시 묻기(HEJO_HOLO_RETRY=1|0, 기본 1)
켜는 법: HEJO_BACKEND=openai HEJO_PLANNER=holo (또는 모델 이름에 holo).

문서(hub.hcompany.ai/models-api/build-an-agent/core-concepts, function-calling)에서 따온 규칙:
- 도구를 tools 로 선언하고 tool_choice="required". 시스템 지시문에 도구 형식 예시를 넣지 않는다.
- 생각 켬(enable_thinking), temperature 0.8. 지난 생각은 다시 보내지 않는다(파싱한 도구 호출만 남긴다).
- 걸음마다 지금 화면을 user 메시지 <observation> 로 감싼다. 그림은 최근 3장만 두고 앞의 것은 글 자리표시로 바꾼다.
- 좌표는 그 그림 기준 0~1000 정수. 끝낼 때는 answer(content).
대화는 과제 하나 동안 이 객체가 들고 있다(history 가 비면 새 과제).
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request

from .protocol import clean_item

SYSTEM = (
    "You are a computer-use agent operating a macOS desktop for the user. Each turn you see the current screenshot "
    "inside <observation> tags. Plan briefly, then call one or more tools to act. Coordinates are integers in [0, 1000] "
    "relative to the screenshot (origin top-left). The user writes in Korean; type Korean text exactly as asked. "
    "When the task is done, or cannot be done, call answer with a short report of the result (in Korean). "
    "Do not call answer before checking on the screen that the result is really there."
)

_XY = {"x": {"type": "integer", "description": "X coordinate as integer in [0, 1000]"},
       "y": {"type": "integer", "description": "Y coordinate as integer in [0, 1000]"}}
_EL = {"element": {"type": "string", "description": "Detailed description of the target UI element"}}


def _fn(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
                                             "parameters": {"type": "object", "properties": props, "required": req}}}


TOOLS = [
    _fn("click", "Click at (x, y) coordinates", {**_EL, **_XY}, ["element", "x", "y"]),
    _fn("double_click", "Double-click at (x, y) coordinates", {**_EL, **_XY}, ["element", "x", "y"]),
    _fn("right_click", "Right-click at (x, y) coordinates", {**_EL, **_XY}, ["element", "x", "y"]),
    _fn("type_text", "Type text at the current keyboard focus", {"text": {"type": "string", "description": "Text to type"}}, ["text"]),
    _fn("press_key", "Press one key, e.g. enter, escape, tab, backspace, up, down",
        {"key": {"type": "string", "description": "Key name"}}, ["key"]),
    _fn("hotkey", "Press a key combination, e.g. [\"cmd\", \"n\"]",
        {"keys": {"type": "array", "items": {"type": "string"}, "description": "Keys pressed together, modifiers first"}}, ["keys"]),
    _fn("scroll", "Scroll at (x, y)", {**_XY, "direction": {"type": "string", "enum": ["up", "down"], "description": "Scroll direction"}},
        ["x", "y", "direction"]),
    _fn("open_app", "Open or bring to front a macOS application by name", {"name": {"type": "string", "description": "Application name, e.g. Calculator, TextEdit, Safari"}}, ["name"]),
    _fn("wait", "Wait for the screen to update and look again", {}, []),
    _fn("answer", "Provide a final answer", {"content": {"type": "string", "description": "The answer content"}}, ["content"]),
]


def _img_part(path):
    b = open(path, "rb").read()
    mime = "image/png" if path.endswith(".png") else "image/jpeg"
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(b).decode()}}


def trim_images(messages, n=3):
    """그림을 최근 n장만 남긴다. HOLO_EVICT=batch(F2)면 n장을 넘을 때 n-1장까지 한 번에 빼서 앞부분 재사용이 두 걸음에 한 번만 끊기게 한다."""
    total = sum(1 for m in messages if m["role"] == "user" and isinstance(m["content"], list)
                for ch in m["content"] if ch.get("type") == "image_url")
    if os.environ.get("HEJO_HOLO_EVICT", os.environ.get("HOLO_EVICT", "batch")) == "batch" and total > n:
        n = n - 1
    seen = 0
    for msg in reversed(messages):
        if msg["role"] != "user" or not isinstance(msg["content"], list):
            continue
        for ch in msg["content"]:
            if ch.get("type") != "image_url":
                continue
            seen += 1
            if seen > n:
                ch.clear(); ch.update({"type": "text", "text": "[screenshot evicted]"})


def to_item(name, a, w, h):
    def px(k, n):
        v = a.get(k)
        return int(round(float(v) * n / 1000)) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    if name in ("click", "double_click", "right_click"):
        x, y = px("x", w), px("y", h)
        if x is None or y is None:
            return None
        return {"op": "click", "x": x, "y": y, "button": "right" if name == "right_click" else "left",
                "count": 2 if name == "double_click" else 1}
    if name == "type_text":
        return {"op": "text", "text": str(a.get("text", ""))}
    if name == "press_key":
        return {"op": "press", "key": str(a.get("key", "")).lower().replace("return", "enter")}
    if name == "hotkey":
        ks = [str(k).lower().replace("command", "cmd").replace("meta", "cmd") for k in (a.get("keys") or [])]
        return {"op": "hotkey", "keys": ks} if len(ks) > 1 else ({"op": "press", "key": ks[0]} if ks else None)
    if name == "scroll":
        x, y = px("x", w), px("y", h)
        return {"op": "scroll", "x": x if x is not None else w // 2, "y": y if y is not None else h // 2,
                "dir": "up" if a.get("direction") == "up" else "down"}
    if name == "open_app":
        return {"op": "open_app", "name": str(a.get("name", ""))}
    if name == "wait":
        return {"op": "inspect"}
    if name == "answer":
        return {"op": "stop", "ok": True, "answer": str(a.get("content", ""))}
    return None


class HoloPlanner:
    def __init__(self, model="Holo4-35B-A3B", base_url=None, think=True, temperature=0.8, max_tokens=4096, timeout=300):
        self.model, self.think, self.temp, self.max_tokens, self.timeout = model, think, temperature, max_tokens, timeout
        self.base = (base_url or os.environ.get("HEJO_BASE_URL", "http://127.0.0.1:18090/v1")).rstrip("/")
        self.msgs, self.pending = [], []     # pending: 지난 걸음의 (tool_call_id, 동작 수)
        self.calls = []                      # 걸음마다 기록(측정용): 시간·토큰·도구
        self.system = os.environ.get("HOLO_SYSTEM") or SYSTEM
        self.override, self.rejects = {}, 0

    def _post(self, body):
        req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def plan(self, text, frame_path, w, h, history, ctx=None):
        frame = frame_path if isinstance(frame_path, str) else list(frame_path)[-1]
        if not history or not self.msgs:
            self.msgs = [{"role": "system", "content": self.system}, {"role": "user", "content": text}]
            self.pending, self.override, self.rejects = [], {}, 0
        else:
            last = history[-1]
            res = list(last.results or [])
            if self.pending:
                for i, (cid, _n) in enumerate(self.pending):
                    r = res[i] if i < len(res) else {}
                    out = self.override.pop(cid, None) or ("ok" if r.get("ok", True) else f"failed: {r.get('error', '')}")
                    self.msgs.append({"role": "tool", "tool_call_id": cid, "content": out})
            elif res:
                self.msgs.append({"role": "user", "content": "No valid tool call was made. " + "; ".join(str(r.get('error', '')) for r in res)})
        self.msgs.append({"role": "user", "content": [{"type": "text", "text": "<observation>\n"}, _img_part(frame),
                                                     {"type": "text", "text": "\n</observation>"}]})
        trim_images(self.msgs, 3)
        body = {"model": self.model, "messages": self.msgs, "tools": TOOLS, "tool_choice": "required",
                "temperature": self.temp, "max_tokens": self.max_tokens,
                "chat_template_kwargs": {"enable_thinking": self.think}}
        t0 = time.monotonic()
        retried = ""
        try:
            d = self._post(body)
            if os.environ.get("HEJO_HOLO_RETRY", os.environ.get("HOLO_RETRY", "1")) == "1" and d["choices"][0].get("finish_reason") == "length":
                retried, d = "length", self._post(body)
        except urllib.error.HTTPError as e:
            if os.environ.get("HEJO_HOLO_RETRY", os.environ.get("HOLO_RETRY", "1")) != "1" or e.code != 500:
                raise
            retried, d = "http500", self._post(body)
        ms = int((time.monotonic() - t0) * 1000)
        m = d["choices"][0]["message"]
        tcs = m.get("tool_calls") or []
        self.msgs.append({"role": "assistant", "content": m.get("content") or "",
                          **({"tool_calls": [{"id": c["id"], "type": "function", "function": c["function"]} for c in tcs]} if tcs else {})})
        items, self.pending, tools = [], [], []
        for c in tcs:
            try:
                a = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                a = {}
            it = to_item(c["function"]["name"], a, w, h)
            it = clean_item(it, w, h) if it else None
            tools.append({"name": c["function"]["name"], "args": a, "ok": it is not None})
            if it:
                items.append(it); self.pending.append((c["id"], 1))
        u, tm = d.get("usage") or {}, d.get("timings") or {}
        self.calls.append({"ms": ms, "in": u.get("prompt_tokens"), "out": u.get("completion_tokens"),
                           "cache_n": tm.get("cache_n"), "prompt_ms": round(tm.get("prompt_ms") or 0), "gen_ms": round(tm.get("predicted_ms") or 0),
                           "reason_chars": len(m.get("reasoning_content") or ""), "retried": retried, "content": (m.get("content") or "")[:300], "tools": tools})
        tokens = {"input": u.get("prompt_tokens", 0), "cached": tm.get("cache_n", 0) or 0, "output": u.get("completion_tokens", 0)}
        return items[:6], [t["args"].get("element", "") for t in tools if t["ok"]][:6], "", tokens, ms, ""

    def close(self):
        pass

