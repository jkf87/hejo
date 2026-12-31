"""app-server 가 willRetry:true 오류(429 다시 붙는 중)를 알리면 실패로 끝내지 않고 기다린다(윈도 측정 00_calc 에서 찾음)."""
import queue

import pytest

from hejo.codex_client import AppServerClient, CodexError


def _client(notes):
    c = AppServerClient.__new__(AppServerClient)
    c.thread_id, c.fresh_thread, c.timeout, c.effort, c.schema, c.backend = "t", False, 5, "low", {}, "app-server"
    c._notes = queue.Queue()
    c.request = lambda method, params, timeout=30.0: (
        [c._notes.put(n) for n in notes], {})[1]
    return c


def test_retry_error_is_waited_out():
    c = _client([{"method": "error", "params": {"error": {"message": "Reconnecting... 1/5"}, "willRetry": True}},
                 {"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": "{\"note\":\"x\",\"memo\":\"\",\"items\":[]}"}}},
                 {"method": "turn/completed", "params": {"turn": {"status": "completed"}}}])
    r = c._ask("hi")
    assert r.data == {"note": "x", "memo": "", "items": []}


def test_final_error_still_fails():
    c = _client([{"method": "error", "params": {"error": {"message": "exceeded retry limit"}, "willRetry": False}}])
    with pytest.raises(CodexError):
        c._ask("hi")
