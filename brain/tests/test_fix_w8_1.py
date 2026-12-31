"""FIX_W8_1: 보내기 직전·직후 확인(sent), 받는 곳이 아닌 창에 글 막기, 플래너 사실, 보낸 0번 되돌림, 읽을 방 판정."""
from test_w8_send import CAPS, ENTER, SUMMARY, Planner, _ev, go, stop
from hejo import server

ME = {"messenger": True, "title": "나"}
OPT = {"type": "task", "text": "요약해서 나와의 채팅으로 보내", "send_only_to": "나"}
TEXT = {"op": "text", "text": SUMMARY}


def p(*batches):
    return Planner([(b, [""] * len(b), "") for b in batches])


def sends(isolated, got, kind="send"):
    return [e for e in _ev(isolated, got) if e.get("type") == kind]


def test_enter_without_focus_is_not_counted_and_replans(isolated):
    got, mac = go(p([TEXT, ENTER], [ENTER], [stop()]), OPT, caps=CAPS, front=dict(ME), focus_seq=[False, True, True])
    fin = server  # noqa
    from test_loop import finish_of
    assert finish_of(got)["ok"]
    assert len(mac.sent) == 1 and len(sends(isolated, got)) == 1 and sends(isolated, got)[0]["sent"] is True


def test_text_still_in_box_allows_one_more_try(isolated):
    from test_loop import finish_of
    got, mac = go(p([TEXT, ENTER], [ENTER], [stop()]), OPT, caps=CAPS, front=dict(ME), sent_seq=[False, True])
    assert finish_of(got)["ok"] and len(mac.sent) == 2
    assert len(sends(isolated, got)) == 1 and len(sends(isolated, got, "send_not_sent")) == 1


def test_text_still_in_box_twice_ends(isolated):
    from test_loop import finish_of
    got, mac = go(p([TEXT, ENTER], [ENTER], [ENTER], [stop()]), OPT, caps=CAPS, front=dict(ME), sent_seq=[False, False])
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_NOT_DELIVERED and len(mac.sent) == 2 and sends(isolated, got) == []


def test_sent_unknown_is_not_retried(isolated):
    from test_loop import finish_of
    got, mac = go(p([TEXT, ENTER], [ENTER], [stop()]), OPT, caps=CAPS, front=dict(ME), sent_seq=[None])
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_UNCERTAIN and len(mac.sent) == 1


def test_after_sent_true_second_send_blocked(isolated):
    from test_loop import finish_of
    # 「보내고 …」: 보낸 뒤 할 일이 남아 모델을 다시 부른다. 그때 두 번째 보내기를 막는다.
    got, mac = go(p([TEXT, ENTER], [TEXT, ENTER], [stop()]), {**OPT, "text": OPT["text"] + "고 창 닫아"}, caps=CAPS,
                  front=dict(ME), sent_seq=[True, True])
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_LIMIT and len(mac.sent) == 1


def test_old_app_without_sent_field_counts_as_before(isolated):
    from test_loop import finish_of
    got, mac = go(p([TEXT, ENTER], [stop()]), OPT, caps=CAPS, front=dict(ME), sent_seq=["absent"])
    assert finish_of(got)["ok"] and len(sends(isolated, got)) == 1 and sends(isolated, got)[0]["sent"] is None


def test_stop_with_zero_sends_is_bounced_once(isolated):
    from test_loop import finish_of
    pl = p([stop(answer="이미 5/5 보냄")], [TEXT, ENTER], [stop()])
    got, mac = go(pl, OPT, caps=CAPS, front=dict(ME))
    assert finish_of(got)["ok"] and len(mac.sent) == 1 and pl.calls == 2   # sent:true 뒤에는 부르지 않는다(TASK_speed)
    assert [e for e in _ev(isolated, got) if e.get("type") == "bounce"]


def test_bounce_only_once(isolated):
    from test_loop import finish_of
    pl = p([stop(answer="이미 보냄")])
    got, mac = go(pl, OPT, caps=CAPS, front=dict(ME))
    assert finish_of(got)["ok"] and pl.calls == 2 and mac.sent == []   # 판정(passk)이 보낸 0번으로 실패로 매긴다


def test_no_bounce_when_really_sent(isolated):
    from test_loop import finish_of
    pl = p([TEXT, ENTER], [stop()])
    got, mac = go(pl, OPT, caps=CAPS, front=dict(ME))
    assert finish_of(got)["ok"] and pl.calls == 1 and not [e for e in _ev(isolated, got) if e.get("type") == "bounce"]


def test_no_bounce_for_reading_task(isolated):
    from test_loop import finish_of
    pl = p([stop(answer="읽음")])
    got, mac = go(pl, {"type": "task", "text": "가나 모임 방 읽어 줘"}, caps=CAPS, front=dict(ME))
    assert finish_of(got)["ok"] and pl.calls == 1


def test_text_blocked_in_group_room_then_replans(isolated):
    from test_loop import finish_of
    front = {"messenger": True, "title": "가나 모임"}
    pl = p([TEXT], [stop(ok=False, answer="못 함")])
    got, mac = go(pl, OPT, caps=CAPS, front=front)
    fin = finish_of(got)
    assert mac.texts == [] and pl.calls == 2 and fin["error"] != server.SEND_REFUSED   # 작업을 끝내지 않고 다시 계획


def test_text_allowed_in_target_and_main_window(isolated):
    from test_loop import finish_of
    for title in ("나", "카카오톡"):
        got, mac = go(p([TEXT], [stop(ok=False, answer="x")]), OPT, caps=CAPS, front={"messenger": True, "title": title})
        assert len(mac.texts) == 1 and mac.texts[0]["text_to"] == "나", title


def test_scan_on_room_behind_counts_as_read(isolated):
    msg = {**OPT, "read_room": "가나 모임"}
    scan = {"op": "scan", "x": 500, "y": 300, "dir": "up", "count": 2}
    got, mac = go(p([scan], [stop(ok=False, answer="x")]), msg, caps=CAPS, front=dict(ME), pages=5, scroll_title="가나 모임")
    reads = sends(isolated, got, "read_at")
    assert reads and all(e["match"] is True for e in reads)
    assert all(i.get("title_is") == "가나 모임" for m in mac.action_msgs for i in m["items"] if i["op"] == "scroll")


def test_planner_gets_messenger_facts(isolated):
    pl = p([{"op": "inspect"}], [TEXT, ENTER], [stop()])
    got, mac = go(pl, {**OPT, "text": OPT["text"] + "고 확인해", "read_room": "가나 모임"}, caps=CAPS, front=dict(ME),
                  windows=["나", "다른 방", "가나 모임"])
    m = pl.ctxs[1]["messenger"]
    assert m["front"] == "나" and m["sends"] == 0 and m["allowed"] == "나" and set(m["open"]) == {"나", "가나 모임"}
    assert pl.ctxs[-1]["messenger"]["sends"] == 1
    from hejo.planner import build_prompt
    txt = build_prompt("x", 10, 10, [], ctx=pl.ctxs[1])
    assert "messages sent in this task: 0" in txt and "«나»" in txt and "다른 방" not in txt


# ---------- TASK_speed: sent:true 뒤에는 모델을 부르지 않고 끝낸다 ----------

def test_sent_true_finishes_without_another_call(isolated):
    from test_loop import finish_of
    pl = p([TEXT, ENTER], [stop()])
    got, mac = go(pl, OPT, caps=CAPS, front=dict(ME), sent_seq=[True])
    fin = finish_of(got)
    assert fin["ok"] and pl.calls == 1 and len(mac.sent) == 1 and "나" in fin["answer"]
    assert [e for e in _ev(isolated, got) if e.get("type") == "sent_finish"]


def test_sent_null_still_uncertain(isolated):
    from test_loop import finish_of
    pl = p([TEXT, ENTER], [stop()])
    got, mac = go(pl, OPT, caps=CAPS, front=dict(ME), sent_seq=[None])
    fin = finish_of(got)
    assert not fin["ok"] and fin["error"] == server.SEND_UNCERTAIN and pl.calls == 1


def test_old_app_without_sent_calls_model_again(isolated):
    from test_loop import finish_of
    pl = p([TEXT, ENTER], [stop()])
    got, mac = go(pl, OPT, caps=CAPS, front=dict(ME), sent_seq=["absent"])
    assert finish_of(got)["ok"] and pl.calls == 2   # sent 를 모르는 옛 앱은 예전대로 모델이 끝낸다


def test_after_send_words_keep_calling():
    from hejo.server import _AFTER_SEND
    assert _AFTER_SEND.search("요약해서 보내고 창 닫아") and _AFTER_SEND.search("보낸 뒤 알려줘")
    assert not _AFTER_SEND.search("요약해서 나와의 채팅으로 한 번만 보내 줘. 다른 방에는 아무것도 보내지 마.")
