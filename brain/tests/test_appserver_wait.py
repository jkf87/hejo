"""FIX_accountguard_1 3: ChatGPT(app-server) 첫 응답이 없을 때. 가짜 app-server(tests/fake_appserver.py)로 되살린다."""
import pathlib
import sys
import time

import pytest
from hejo import codex_client as cc
from hejo.codex_client import NO_REPLY, AppServerClient, CodexError
from hejo.server import NO_REPLY_ANSWER, SLOW_TEXT, fail_answer
from test_fix_w5_1 import finish_of, run, setup
from test_loop import control_task

FAKE = pathlib.Path(__file__).parent / "fake_appserver.py"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    wrap = tmp_path / "codex"
    wrap.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE}\n")
    wrap.chmod(0o755)
    monkeypatch.setattr(cc, "CODEX_BIN", str(wrap))
    monkeypatch.delenv("HEJO_MODE", raising=False)
    cnt = tmp_path / "count"
    monkeypatch.setenv("FAKE_APPSERVER_COUNT", str(cnt))

    def make(mode, restart=True, timeout=4.0):
        monkeypatch.setenv("FAKE_APPSERVER_MODE", mode)
        c = AppServerClient("sys", {"type": "object"}, timeout=timeout)
        c.slow_s, c.restart_s = 0.3, 0.6
        c.events, c.slows = [], []
        c.trace = c.events.append
        c.on_slow = lambda: c.slows.append(time.monotonic())
        c.may_restart = lambda: restart
        c.count = lambda: int(cnt.read_text())
        return c
    yield make


def test_ok_reply_no_notice(fake):
    c = fake("ok")
    r = c.ask("x")
    c.close()
    assert r.data["items"][0]["op"] == "stop" and c.slows == [] and c.events == []


def test_silent_server_notice_restart_once_then_plain_end(fake):
    # 12:59 증상(turn 은 받았는데 알림이 없다)을 되살린 것: 지금은 0.3초에 알림, 0.6초에 한 번 다시 띄우고, 또 없으면 끝
    c = fake("silent")
    t0 = time.monotonic()
    with pytest.raises(CodexError) as e:
        c.ask("x")
    dt = time.monotonic() - t0
    c.close()
    assert str(e.value) == NO_REPLY and dt < 2.5
    assert len(c.slows) == 1 and c.count() == 2
    kinds = [next(iter(ev)) for ev in c.events]
    assert kinds == ["slow", "restart", "end"] and c.events[-1]["end"] == "no reply"


def test_silent_once_recovers_after_restart(fake):
    c = fake("silent_once")
    r = c.ask("x")
    c.close()
    assert r.data["items"][0]["answer"] == "끝" and c.count() == 2
    assert c.events[-1]["end"] == "ok" and c.events[-1]["restarted"]


def test_no_restart_after_actions(fake):
    c = fake("silent", restart=False)
    with pytest.raises(CodexError) as e:
        c.ask("x")
    c.close()
    assert str(e.value) == NO_REPLY and c.count() == 1 and c.events[-1]["restart_allowed"] is False


def test_retry_errors_are_not_progress(fake):
    c = fake("retry")
    with pytest.raises(CodexError):
        c.ask("x")
    c.close()
    assert c.count() == 2 and any("restart" in ev for ev in c.events) and c.events[-1]["retries"] > 0


def test_progress_is_not_restarted(fake):
    c = fake("slow_progress")
    r = c.ask("x")
    c.close()
    assert r.data and c.count() == 1 and len(c.slows) == 1   # 생각 중 알림이 있으면 다시 띄우지 않고 늦음만 알림


def test_broken_bytes_do_not_kill_reader(fake):
    # 예전에는 깨진 바이트 하나로 읽는 스레드가 죽어 시간 초과까지 기다렸다(끝 알림이 없음)
    c = fake("badbytes")
    r = c.ask("x")
    c.close()
    assert r.data["items"][0]["answer"] == "끝"


def test_trace_has_no_prompt_text(fake, capsys):
    c = fake("silent")
    c.trace = cc._trace
    with pytest.raises(CodexError):
        c.ask("비밀 지시 글")
    c.close()
    err = capsys.readouterr().err
    assert "codex_wait" in err and "비밀" not in err


def test_plain_answer():
    assert fail_answer("brain: CodexError: app-server no reply") == NO_REPLY_ANSWER
    assert fail_answer("brain: CodexError: app-server turn timeout") == NO_REPLY_ANSWER


class _SlowClient:
    def __init__(self):
        self.on_slow, self.may_restart = None, None


class _SlowPlanner:
    """첫 판단에서 늦음 알림을 부르고 답 없이 끝나는 플래너."""
    def __init__(self):
        self.client = _SlowClient()
        self.allowed = None

    def plan(self, text, frame_path, w, h, history, ctx=None):
        self.allowed = self.client.may_restart()
        self.client.on_slow()
        time.sleep(0.2)
        raise CodexError(NO_REPLY)


def test_brain_shows_slow_and_ends_plainly():
    p = _SlowPlanner()

    async def go():
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert SLOW_TEXT in mac.status_texts and p.allowed is True
    assert not f["ok"] and f["answer"] == NO_REPLY_ANSWER
