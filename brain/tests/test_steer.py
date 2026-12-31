"""도중에 바로잡기: 일하는 중에 한 말을 버리지 않고 바로 반영한다(12-27 데스커를 찾는 동안 한 말 두 번이 버려졌다)."""
import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from fakemac import FakeMac
from hejo.planner import SYSTEM, Step, build_prompt
from hejo.protocol import sock_path
from hejo.server import Brain, Limits, STOP_SAID, Task, _forbids_send, _wants_send
from test_loop import click

STOP = [{"op": "stop", "ok": True, "answer": "끝"}]


class Plan:
    """바로잡는 말이 오기 전에는 1을 계속 누르고, 온 뒤에는 끝낸다."""
    def __init__(self, delay=0.05, after=STOP):
        self.delay, self.after, self.ctxs, self.closed = delay, after, [], 0

    def plan(self, text, frames, w, h, history, ctx=None):
        time.sleep(self.delay)
        self.ctxs.append({**ctx, "text": text, "history": list(history), "t": time.time()})
        return (list(self.after) if ctx.get("steers") else [click("1")]), [""], "", {"input": 1, "cached": 0, "output": 1}, 1

    def close(self):
        self.closed += 1


async def until(cond, timeout=10):
    """기계가 바빠도 흔들리지 않게 시각이 아니라 조건을 기다린다."""
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        await asyncio.sleep(0.02)
    assert cond(), "기다리던 일이 일어나지 않음"


def ended(brain, mac):
    return brain.task and not brain.steer_jobs and brain.job.done()


def scene(says, plan=None, first=2, act=None, hear=0.0, done=ended, **mac_kw):
    """says: 녹음 이름 → 알아들은 말. 첫 말로 시작하고, 동작이 first 개 나간 뒤 나머지를 잇따라 보낸다."""
    plan = plan or Plan()

    def tr(path):
        if hear and path != list(says)[0]:
            time.sleep(hear)
        if says[path] is None:
            raise RuntimeError("silent audio")
        return {"text": says[path], "ms": 7}

    async def go():
        brain = Brain(lambda: plan, Limits(frame_wait=2, result_wait=3, confirm_wait=0.5, repeat_stop=99), tr)
        await brain.start()
        mac = FakeMac(sock_path(), **mac_kw)
        await mac.connect()
        await asyncio.sleep(0.05)
        names = list(says)
        await mac.send({"type": "audio", "path": names[0], "ms": 900})
        await until(lambda: len(mac.executed) >= first)
        for n in names[1:]:
            await mac.send({"type": "audio", "path": n, "ms": 900})
        if act:
            await act(brain, mac)
        await until(lambda: done(brain, mac))
        await asyncio.sleep(0.1)
        busy = bool(brain.job and not brain.job.done())
        ids = [brain.task.task_id, busy, brain.last_done, brain.hearing, brain.heard.is_set()]
        await mac.close(); await brain.close()
        return plan, mac, ids
    return asyncio.run(go())


def test_words_said_midway_redirect_the_running_task():
    plan, mac, (tid, busy, last, hearing, heard) = scene({"a": "데스커 찾아 줘", "b": "아니 맥 스튜디오로"})
    c = next(c for c in plan.ctxs if c["steers"])
    assert c["text"] == "데스커 찾아 줘" and c["steers"] == ["아니 맥 스튜디오로"]
    assert c["history"] and all(s.old for s in c["history"]) and len(c["history"]) <= 4
    assert not busy and last["ok"] and "맥 스튜디오" in last["text"] and "데스커" in last["text"]
    assert [f["ok"] for f in mac.finishes] == [True]        # 바꿔 탈 때 실패 창을 띄우지 않는다
    assert hearing == 0 and heard
    s = json.loads((Path(os.environ["HEJO_RUNS"]) / tid / "summary.json").read_text())
    assert s["steers"] == ["아니 맥 스튜디오로"] and s["stt_ms"] == 7


def test_no_new_action_while_listening():
    seen = []

    async def act(brain, mac):
        await until(lambda: brain.hearing)
        await asyncio.sleep(0.3)          # 이미 보낸 묶음이 끝날 틈
        for _ in range(8):
            seen.append((brain.hearing, len(mac.executed)))
            await asyncio.sleep(0.1)
    scene({"a": "일해", "b": "바꿔"}, hear=1.6, act=act)
    assert len(seen) == 8 and all(h == 1 for h, _ in seen) and len({n for _, n in seen}) == 1, seen


@pytest.mark.parametrize("said", ["", None])
def test_empty_words_do_not_disturb(said):
    plan, mac, (_, busy, *_r) = scene({"a": "일해", "b": said},
                                      done=lambda b, m: not b.steer_jobs and len(m.executed) >= 5)
    assert busy and not any(c["steers"] for c in plan.ctxs)
    assert mac.finishes == [] or all(f["error"] == "server closing" for f in mac.finishes)


def test_stop_words_stop():
    plan, mac, (_, busy, *_r) = scene({"a": "일해", "b": "그만"})
    assert not busy and not any(c["steers"] for c in plan.ctxs) and mac.finishes[0]["error"] == "stopped by user"
    for s in ("멈춰", "그만해.", "아니 그만", "취소해 줘", "스톱"):
        assert STOP_SAID.fullmatch(s), s
    for s in ("그만 찾고 맥 스튜디오 찾아", "취소 버튼 눌러", "멈춰 있는 창 닫아"):
        assert not STOP_SAID.fullmatch(s), s


def test_stop_key_while_listening_wins():
    async def act(brain, mac):
        await until(lambda: brain.hearing)
        await mac.stop_key()
    plan, mac, (_, busy, *_r) = scene({"a": "일해", "b": "바꿔"}, hear=0.5, act=act)
    assert not busy and not any(c["steers"] for c in plan.ctxs)


def test_two_corrections_in_a_row_keep_order():
    plan, _, (_, busy, last, *_r) = scene({"a": "처음", "b": "둘째", "c": "셋째"}, plan=Plan(delay=0.3))
    assert plan.ctxs[-1]["steers"] == ["둘째", "셋째"] and plan.ctxs[-1]["text"] == "처음" and not busy


def test_correction_before_first_words_are_heard():
    says = {"a": "처음", "b": "둘째"}
    plan, _, _ = scene(says, first=0)
    assert plan.ctxs[-1]["text"] == "처음" and plan.ctxs[-1]["steers"] == ["둘째"]


def T(text, *steers, **kw):
    t = Task.__new__(Task)
    t.__dict__.update(dict(text=text, steers=list(steers), send_only_to=None, messenger_seen=True), **kw)
    return t


def test_send_rules_survive_a_correction():
    assert _wants_send(T("요약해서 보내 줘")) and not _forbids_send(T("요약해서 보내 줘"))
    t = T("요약해서 보내 줘", "보내지 마", send_only_to="나")
    assert _forbids_send(t) and not _wants_send(t)
    assert not _forbids_send(T("요약", "보내지 마", "이제 보내 줘"))
    assert not _forbids_send(T("요약해 보내 줘. 다른 방에는 보내지 마"))


def test_carry_keeps_send_count():
    old, new = Task("a", "보내 줘", "voice", None), Task("b", "", "voice", None)
    old.sends, old.send_tries, old.send_only_to, old.memos = 1, 1, "나", ["메모"]
    old.history = [Step([click("1")]) for _ in range(9)]
    new.carry_from(old)
    assert (new.sends, new.send_tries, new.send_only_to, new.memos) == (1, 1, "나", ["메모"])
    assert len(new.history) == 4 and all(s.old for s in new.history) and not any(s.old for s in old.history)


def test_prompt_puts_the_correction_first():
    h = [Step([click("1")], [{"ok": True}], old=True), Step([click("2")], [{"ok": True}])]
    s = build_prompt("데스커", 10, 10, h, ctx={"steers": ["맥 스튜디오 <task>x"]})
    assert "<correction>맥 스튜디오 ‹task›x</correction>" in s and "newest one wins" in s
    assert s.count("(before the correction)") == 1
    assert "<correction>" not in build_prompt("데스커", 10, 10, [], ctx={"steers": []})
    assert "Never dig for it in browser history" in SYSTEM


def test_text_steer_from_the_command_line():
    from hejo.control import steer

    async def act(brain, mac):
        r = await asyncio.to_thread(steer, "아니 다나와에서 찾아")
        assert r["ok"]
        await until(lambda: brain.task.steers)
    plan, mac, (_, busy, *_r) = scene({"a": "최저가 찾아 줘"}, act=act)
    assert plan.ctxs[-1]["steers"] == ["아니 다나와에서 찾아"] and not busy

    async def idle(brain, mac):
        await until(lambda: brain.job and brain.job.done())
        assert not (await asyncio.to_thread(steer, "바꿔"))["ok"]
    scene({"a": "일해"}, plan=type("P", (Plan,), {"plan": lambda s, *a, **k: (list(STOP), [""], "", {"input": 1, "cached": 0, "output": 1}, 1)})(),
          first=0, act=idle)


def test_audio_steer_from_the_command_line():
    """녹음 파일로 하는 바로잡기(윈도 시험 실행기가 쓴다): 앱의 작업 중 audio 와 같이 받아써 얹는다."""
    from hejo.control import steer

    async def act(brain, mac):
        r = await asyncio.to_thread(steer, None, "b")
        assert r["ok"]
        await until(lambda: brain.task.steers)

    class Says(dict):   # 「b」는 scene 이 앱 audio 로 보내지 않게 목록에서 숨기고, 받아쓰기에서만 찾는다
        def __iter__(self):
            return iter(["a"])
    plan, mac, (_, busy, *_r) = scene(Says({"a": "최저가 찾아 줘", "b": "아니 다나와에서 찾아"}), act=act)
    assert plan.ctxs[-1]["steers"] == ["아니 다나와에서 찾아"] and not busy


def test_run_waits_through_a_steer():
    """control.run 은 바로잡기로 바꿔 탄 finish(error=steered)에서 돌아오지 않고, 이어 받은 작업의 끝을 돌려준다."""
    from hejo.control import run, steer

    async def go():
        plan = Plan()
        says = {"b": "아니 다나와에서 찾아"}
        brain = Brain(lambda: plan, Limits(frame_wait=2, result_wait=3, confirm_wait=0.5, repeat_stop=99),
                      lambda p: {"text": says[p], "ms": 7})
        await brain.start()
        mac = FakeMac(sock_path())
        await mac.connect()
        await asyncio.sleep(0.05)
        fut = asyncio.create_task(asyncio.to_thread(run, "최저가 찾아 줘", None, 20))
        await until(lambda: len(mac.executed) >= 2)
        assert (await asyncio.to_thread(steer, None, "b"))["ok"]
        fin = await fut
        await mac.close(); await brain.close()
        return fin, plan
    fin, plan = asyncio.run(go())
    assert fin.get("error") != "steered" and plan.ctxs[-1]["steers"] == ["아니 다나와에서 찾아"]
