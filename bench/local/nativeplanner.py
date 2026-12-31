"""카드 권장 형식(uimate|fara)으로 묻는 플래너. 브레인의 plan() 꼴을 따른다(bench 전용, 브레인 코드는 그대로)."""
from __future__ import annotations
import os, time
import native
from run import post_native
from hejo.protocol import clean_item
from hejo import codex_client as cc


class NativePlanner:
    def __init__(self, mode, model, base_url, think=True, max_tokens=4096, timeout=180):
        self.mode, self.model, self.think, self.max_tokens, self.timeout = mode, model, think, max_tokens, timeout
        self.base = cc.check_base_url(base_url)

    def plan(self, text, frame_path, w, h, history, ctx=None):
        frame = frame_path if isinstance(frame_path, str) else list(frame_path)[-1]
        hist = [{"items": st.items} for st in history]
        system, user = native.build(self.mode, text, hist)
        t0 = time.monotonic()
        raw, tokens = post_native(self.base, self.model, system, user, frame, self.timeout, self.max_tokens, self.think)
        its, memo = native.to_items(self.mode, raw, w, h)
        items = [c for c in (clean_item(i, w, h) for i in its) if c][:6]
        return items, [""] * len(items), "", tokens, int((time.monotonic() - t0) * 1000), memo

    def close(self):
        pass
