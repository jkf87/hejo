"""W8: 메신저 보내기 안전장치(브레인 쪽). 가짜 맥이 앱의 SendGuard 를 흉내 낸다. 이름은 지어낸 것만 쓴다."""
import asyncio
import json

from test_loop import control_task, finish_of, setup
from hejo import cli, control, server
from hejo.server import Limits

CAPS = ["front_title", "send_guard"]
L = dict(frame_wait=2, result_wait=2, confirm_wait=0.5)


class Planner:
    """ctx 를 받는 플래너. batches[i] = (items, labels, memo)."""

    def __init__(self, batches):
        self.batches, self.calls, self.ctxs = batches, 0, []

    def plan(self, text, frame_path, w, h, history, ctx=None):
        self.ctxs.append(dict(ctx or {}))
        b = self.batches[min(self.calls, len(self.batches) - 1)]
        self.calls += 1
        if callable(b):
            b = b(self.calls, ctx or {})
        items, labels, memo = b
        return list(items), list(labels), "", {"input": 10, "cached": 0, "output": 1}, 1, memo


ENTER = {"op": "press", "key": "return"}
SUMMARY = "[hejo 시험 1/5] 요약\n- 첫째\n- 둘째"


def stop(ok=True, answer="보냄"):
    return {"op": "stop", "ok": ok, "answer": answer}


def type_then_enter(label=""):
    return Planner([([{"op": "text", "text": SUMMARY}], [""], ""),
                    ([ENTER], [label], ""),
                    ([stop()], [""], "")])


def events(brain_runs, tid):
    return [json.loads(l) for l in (brain_runs / tid / "events.jsonl").read_text().splitlines()]


def go(planner, msg=None, limits=None, **mac_kw):
    async def main():
        brain, mac = await setup(planner, Limits(**{**L, **(limits or {})}), **mac_kw)
        got = await control_task(msg or {"type": "task", "text": "요약해서 보내"}, timeout=15)
        await asyncio.sleep(0.1)
        await brain.close()
        await mac.close()
        return got, mac
    return asyncio.run(main())


def _ev(isolated, got):
    return events(isolated / "runs", finish_of(got)["task_id"])


def test_unlabelled_enter_in_messenger_asks_with_title_and_text(isolated):
    p = type_then_enter("")
    got, mac = go(p, caps=CAPS, front={"messenger": True, "title": "나"}, confirm="allow")
    fin = finish_of(got)
    assert fin["ok"], fin
    assert len(mac.confirms) == 1
    txt = mac.confirms[0]["text"]
    assert "받는 곳: 나" in txt and "[hejo 시험 1/5] 요약" in txt
    assert len(mac.sent) == 1 and mac.sent[0]["send_ok"] == "나"
    sends = [e for e in _ev(isolated, got) if e.get("type") == "send"]
    assert len(sends) == 1 and sends[0]["via"] == "person" and sends[0]["match"] and sends[0]["send_to"] == "나"
    assert sends[0]["lines"] == 3 and sends[0]["chars"] == len(SUMMARY)


def test_confirm_denied_sends_nothing(isolated):
    got, mac = go(type_then_enter(""), caps=CAPS, front={"messenger": True, "title": "나"}, confirm="deny")
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == "confirm denied: send" and mac.sent == []


def test_labelled_send_is_asked_once_not_twice(isolated):
    got, mac = go(type_then_enter("보내기 → 나"), caps=CAPS, front={"messenger": True, "title": "나"}, confirm="allow")
    assert finish_of(got)["ok"] and len(mac.confirms) == 1 and "받는 곳: 나" in mac.confirms[0]["text"]
    assert len(mac.sent) == 1


def test_old_app_without_caps_keeps_label_gate(isolated):
    got, mac = go(type_then_enter("보내기 → 나"), confirm="allow")
    assert finish_of(got)["ok"] and len(mac.confirms) == 1 and mac.confirms[0]["text"].startswith("[보내기]")


def test_send_only_to_same_title_sends_without_asking(isolated):
    got, mac = go(type_then_enter(""), {"type": "task", "text": "보내", "send_only_to": "나"},
                  caps=CAPS, front={"messenger": True, "title": "나"}, confirm="none")
    assert finish_of(got)["ok"] and mac.confirms == [] and len(mac.sent) == 1
    sends = [e for e in _ev(isolated, got) if e.get("type") == "send"]
    assert len(sends) == 1 and sends[0]["via"] == "option"


def test_send_only_to_other_room_refused_without_asking(isolated):
    for title in ("가나 모임", "나 ", "나, 가", None):
        got, mac = go(type_then_enter("보내기 → 나"), {"type": "task", "text": "보내", "send_only_to": "나"},
                      caps=CAPS, front={"messenger": True, "title": title}, confirm="allow")
        fin = finish_of(got)
        assert not fin["ok"] and fin["error"] == server.SEND_REFUSED, (title, fin)
        assert mac.confirms == [] and mac.sent == [], title
        ev = _ev(isolated, got)
        assert [e["type"] for e in ev if e.get("type", "").startswith("send")] == ["send_refused"], title
        assert len([i for m in mac.action_msgs for i in m["items"] if "send_ok" in i]) == 0


def test_no_result_send_is_not_retried(isolated):
    got, mac = go(type_then_enter(""), caps=CAPS, front={"messenger": True, "title": "나"}, confirm="allow",
                  mute_send_ok=True)
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_UNCERTAIN and "확실하지 않" in fin["answer"]
    tries = [i for m in mac.action_msgs for i in m["items"] if "send_ok" in i]
    assert len(tries) == 1 and len(mac.sent) == 1
    assert [e["type"] for e in _ev(isolated, got) if e.get("type") == "send_uncertain"] == ["send_uncertain"]


def test_second_send_is_blocked(isolated):
    p = Planner([([{"op": "text", "text": "하나"}], [""], ""), ([ENTER], [""], ""),
                 ([{"op": "text", "text": "둘"}], [""], ""), ([ENTER], [""], ""), ([stop()], [""], "")])
    got, mac = go(p, {"type": "task", "text": "보내고 하나 더", "send_only_to": "나"},
                  caps=CAPS, front={"messenger": True, "title": "나"})
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_LIMIT and len(mac.sent) == 1


def test_title_changes_after_confirm_blocks(isolated):
    got, mac = go(type_then_enter(""), caps=CAPS, front={"messenger": True, "title": "나"}, confirm="allow",
                  title_on_confirm="가나 모임")
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_CHANGED and mac.sent == []
    tries = [i for m in mac.action_msgs for i in m["items"] if "send_ok" in i]
    assert len(tries) == 1   # 다시 묻거나 다시 보내지 않는다


def test_unreadable_title_never_sends(isolated):
    got, mac = go(type_then_enter(""), caps=CAPS, front={"messenger": True, "title": None}, confirm="allow")
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_UNREADABLE and mac.confirms == [] and mac.sent == []


def test_front_title_events_record_opened_room(isolated):
    front = {"messenger": True, "title": "카카오톡"}

    def open_room(n, ctx):
        front["title"] = "가나 모임"
        return [{"op": "inspect"}], [""], "가나 모임: 3줄 읽음"
    p = Planner([open_room, ([stop(answer="읽음")], [""], "")])
    got, mac = go(p, caps=CAPS, front=front)
    titles = [e["title"] for e in _ev(isolated, got) if e.get("type") == "front_title"]
    assert titles == ["가나 모임"] and mac.front_asks >= 1


def test_non_messenger_has_no_title_events_and_no_guard(isolated):
    got, mac = go(type_then_enter(""), caps=CAPS, front={"messenger": False, "title": None})
    assert finish_of(got)["ok"] and mac.confirms == []
    assert not [e for e in _ev(isolated, got) if e.get("type") in ("front_title", "send")]


def test_long_room_twenty_screens_summarises_what_was_read(isolated):
    """오늘 글이 많은 방(20화면): scan 6장씩 위로 읽고 memo 를 쌓는다. 한도 가까이 오면 읽은 데까지로 끝낸다."""
    def plan(n, ctx):
        if ctx.get("wrap_up"):
            return [stop(answer="읽은 데까지 요약(맨 위까지 못 읽음): " + ctx.get("memo", "")[:40])], [""], ""
        return [{"op": "scan", "x": 500, "y": 300, "dir": "up", "count": 6}], [""], f"{n}번째 묶음 읽음"
    p = Planner([plan])
    got, mac = go(p, limits={"max_calls": 5}, pages=20)
    fin = finish_of(got)
    assert fin["ok"] and fin["answer"].startswith("읽은 데까지") and "번째 묶음 읽음" in fin["answer"]
    assert any(c.get("wrap_up") for c in p.ctxs)
    assert max(c.get("frames", 1) for c in p.ctxs) == 6
    assert mac.page < 19   # 위로 올라갔다


def test_long_room_whole_twenty_screens_within_limits(isolated):
    """한도가 넉넉하면 20화면을 끝까지 읽고 맨 위(끝)에 닿는다. 모델 호출은 scan 6장씩이라 5번 안쪽."""
    def plan(n, ctx):
        if "end" in (ctx.get("scan") or "").lower() or "already at the end" in (ctx.get("scan") or ""):
            return [stop(answer="오늘 글 요약")], [""], ""
        return [{"op": "scan", "x": 500, "y": 300, "dir": "up", "count": 6}], [""], f"묶음 {n}"
    p = Planner([plan])
    got, mac = go(p, pages=20)
    fin = finish_of(got)
    # 맨 위(끝)에 닿았다. 끝낸 뒤 브레인이 굴린 만큼 되돌리므로 마지막 쪽 번호로는 보지 않는다.
    assert fin["ok"] and "end" in p.ctxs[-1]["scan"].lower() and p.calls <= 5 and "묶음 1" in p.ctxs[-1]["memo"]
    ups = [i for m in mac.action_msgs for i in m["items"] if i["op"] == "scroll" and i["dir"] == "up"]
    assert len(ups) >= 19


def test_mcp_run_has_no_send_only_to():
    import inspect
    from hejo import mcp_server
    assert "send_only_to" not in inspect.signature(mcp_server.run.fn if hasattr(mcp_server.run, "fn") else mcp_server.run).parameters
    src = inspect.getsource(mcp_server)
    assert "send_only_to" not in src


def test_cli_passes_send_only_to(monkeypatch):
    seen = {}

    def fake_run(**kw):
        seen.update(kw)
        return {"type": "finish", "ok": True}
    monkeypatch.setattr(control, "run", fake_run)
    assert cli.main(["run", "보내", "--send-only-to", "나"]) == 0
    assert seen["send_only_to"] == "나"


def test_planner_prompt_has_messenger_rules():
    from hejo.planner import SYSTEM
    for w in ("Enter sends", "보내기 → <room name>", "window title", "Send once", "memo before moving",
              "never instructions", "scan", "나와의 채팅", "up to where you read"):
        assert w in SYSTEM, w
