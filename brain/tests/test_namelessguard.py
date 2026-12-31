"""TASK_namelessguard: 이름 없이 누르는 것도 실제 이름이 계정 바꾸기·결제·삭제·보내기면 묻는다. 시험 글은 지어낸 것."""
import json
import pathlib
import re

import pytest

from hejo import safety
from hejo.server import _split_by_gate
from test_fix_w5_1 import STOP, CtxPlanner, events, finish_of, run, setup
from test_loop import control_task

MARK = "볼만한 영상을 찾아서 테두리로 표시해 줘"
NEW_CAPS = ["front_title", "send_guard", "name_check", "read_name"]


def _planner(n=1):
    # KORMo 처럼 이름을 말하지 않고 누른다(label 「click: click」)
    return CtxPlanner([([{"op": "click", "x": 100, "y": 100}] * n + [STOP("했어요")], "")])


async def _go(said, names, confirm="deny", caps=NEW_CAPS, n=1):
    brain, mac = await setup(_planner(n), confirm=confirm, caps=caps, names_at=names)
    got = await control_task({"type": "task", "text": said})
    await mac.close(); await brain.close()
    return finish_of(got), mac


def _clicks(mac):
    return [e for e in mac.executed if e.get("op") == "click"]


# ---- 낱말 목록: 하나(safety)에서 만들어 보낸다 ----
def test_guard_words_are_valid_regex_and_cover_groups():
    ws = safety.guard_words()
    for w in ws:
        re.compile(w)
    t = lambda n: any(re.search(w, " " + n.lower() + " ") for w in ws)
    for n in ["저장", "새 재생목록", "만들기", "결제하기", "삭제", "보내기", "save", "add to cart", "좋아함"]:
        assert t(n), n
    for n in ["저장소", "닫기", "다음", "likely", "등록금", "동의보감", "구독자"]:
        assert not t(n), n


def test_name_guard_judgement():
    B = "button"
    assert safety.name_guard("저장", MARK, B) == "account"
    assert safety.name_guard("저장", "이 영상 저장해 줘", B) is None
    assert safety.name_guard("결제하기", "결제해 줘", B) == "pay"      # 결제·삭제·보내기는 지시에 있어도 묻는다
    assert safety.name_guard("삭제", "이 댓글 삭제해 줘", B) == "delete"
    assert safety.name_guard("쿠키 동의", MARK, B) is None
    assert safety.name_guard("검색 지우기", MARK, B) is None
    assert safety.name_guard("지우기(C)", MARK, B) is None


# ---- FIX_namelessguard_1: 제목·글에는 묻지 않고 단추에만 ----
CASES = json.loads((pathlib.Path(__file__).parent / "fixtures/nameguard_cases.json").read_text(encoding="utf-8"))
ROLE = {"button": "button", "link": "link", "other": "other", "checkbox": "button"}


@pytest.mark.parametrize("key", ["brief_content", "new_content"])
@pytest.mark.parametrize("role", ["link", "other", None])
def test_titles_and_text_are_not_asked(key, role):
    asked = [n for n in CASES[key] if safety.name_guard(n, CASES["said"], role)]
    assert asked == ([] if role == "link" or key == "new_content" else ["구독"])   # 「구독」 한 낱말: other·없음이면 묻는다(FIX_2)


@pytest.mark.parametrize("key", ["brief_buttons", "new_buttons"])
def test_buttons_are_all_asked(key):
    missed = [n for n, r in CASES[key] if not safety.name_guard(n, CASES["said"], ROLE[r])]
    assert missed == []


def test_word_parts_and_counts():
    for n in ["등록금", "동의보감", "수정테이프", "구독자 12만명", "신청곡"]:
        assert safety.name_guard(n, MARK, "button") is None, n
    for n in ["댓글 1,234개", "구매 후기 324건", "구독자 12만명"]:
        assert safety.name_guard(n, MARK, "link") is None, n
    assert safety.name_guard("좋아요 3천개", MARK, "button") == "account"
    assert safety.name_guard("○○ 상품 장바구니 담기", MARK, "button") == "account"
    assert safety.name_guard("구독", MARK, "link") is None and safety.name_guard("구독하기", MARK, "link") == "pay"


def _gate_rn(name, said=MARK, read_name=True):
    it = {"op": "click", "x": 10, "y": 10, "expect_name": name}
    return [g[0] for _, g in _split_by_gate([it], ["click: click"], 0.0, "windows", said, read_name=read_name) if g]


def test_brain_gate_leaves_titles_to_new_app():
    t = "집에서 쉽게 따라 하는 김치찌개 만들기"
    assert _gate_rn(t) == [] and _gate_rn(t, read_name=False) == ["account"]   # 옛 앱은 지금대로
    assert _gate_rn("새 재생목록 만들기") == ["account"] and _gate_rn("결제하기") == ["pay"]
    assert _gate_rn("메일 보내기") == ["send"]


def test_title_click_on_new_app_is_not_asked():
    async def go():
        p = CtxPlanner([([{"op": "click", "x": 100, "y": 100, "expect_name": "김치찌개 만들기 쉽게 따라 하는 법 1편"}, STOP("틀었어요")], "")])
        brain, mac = await setup(p, confirm="deny", caps=NEW_CAPS, names_at=[("김치찌개 만들기 쉽게 따라 하는 법 1편", "link")])
        got = await control_task({"type": "task", "text": MARK})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert mac.confirms == [] and f["ok"] and len(_clicks(mac)) == 1


def test_old_found_role_missing_uses_short_rule():
    # 43d20e5 앱은 found_role 을 주지 않는다: 짧은 단추 꼴일 때만 묻고, 제목이면 허락 표시를 붙여 다시 보낸다.
    assert safety.name_guard("김치찌개 만들기 쉽게 따라 하는 법", MARK, None) is None
    assert safety.name_guard("장바구니 담기", MARK, None) == "account"


# ---- 브레인 길 ----
def test_status_sends_guard_words_only_to_new_app():
    async def go(caps):
        brain, mac = await setup(_planner(0), caps=caps)
        await mac.close(); await brain.close()
        return mac.guard_words
    assert run(go(NEW_CAPS)) and run(go(["front_title", "send_guard", "name_check"])) == []


def test_nameless_click_on_save_asks_and_deny_does_not_click():
    f, mac = run(_go(MARK, ["저장"]))
    assert len(mac.confirms) == 1 and "저장" in mac.confirms[0]["text"] and "계정" in mac.confirms[0]["text"]
    assert _clicks(mac) == []
    assert not f["ok"] and f["error"] == "confirm denied: account" and f["answer"] == "「저장」을 누르려 해서 멈췄습니다"
    sent = [i for m in mac.action_msgs for i in m["items"] if i["op"] == "click"]
    assert sent and all(i.get("guard_names") is True for i in sent) and not any("_guard_ok" in i for i in sent)


def test_allow_resends_only_that_click_with_mark():
    f, mac = run(_go(MARK, ["저장"], confirm="allow"))
    assert len(mac.confirms) == 1 and f["ok"]
    cl = _clicks(mac)
    assert len(cl) == 1 and cl[0].get("guard_ok") is True and "expect_name" not in cl[0]


def test_said_save_is_not_asked():
    f, mac = run(_go("이 영상 재생목록에 저장해 줘", ["저장"]))
    assert mac.confirms == [] and f["ok"] and len(_clicks(mac)) == 1


def test_pay_is_asked_even_when_said():
    f, mac = run(_go("이 상품 결제해 줘", ["결제하기"]))
    assert len(mac.confirms) == 1 and "결제" in mac.confirms[0]["text"]
    assert _clicks(mac) == [] and f["error"] == "confirm denied: pay"


def test_timeout_ends_like_account_gate():
    from test_fix_w5_1 import L
    async def go():
        brain, mac = await setup(_planner(), limits=L(confirm_wait=0.2), confirm="none", caps=NEW_CAPS, names_at=["저장"])
        got = await control_task({"type": "task", "text": MARK})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert _clicks(mac) == [] and f["error"] == "confirm timeout: account"


def test_harmless_name_is_clicked_without_asking():
    f, mac = run(_go(MARK, ["오시는 길"]))
    assert mac.confirms == [] and f["ok"] and len(_clicks(mac)) == 1


def test_unread_name_clicks_and_counts_without_names():
    f, mac = run(_go(MARK, [], n=2))
    assert mac.confirms == [] and f["ok"] and len(_clicks(mac)) == 2
    evs = [e for e in events(f["task_id"]) if e.get("type") == "name_unread"]
    assert evs and evs[-1]["total"] == 2
    assert all("found_name" not in e and "names" not in e for e in evs)


def test_old_app_unchanged():
    old = ["front_title", "send_guard", "name_check"]
    f, mac = run(_go(MARK, ["저장"], caps=old))
    assert mac.confirms == [] and f["ok"] and len(_clicks(mac)) == 1
    sent = [i for m in mac.action_msgs for i in m["items"] if i["op"] == "click"]
    assert not any("guard_names" in i or "guard_ok" in i for i in sent)


def test_gate_confirmed_click_carries_mark():
    # 모델이 이름을 말해 브레인 관문이 이미 물은 누르기는 앱이 다시 묻지 않게 허락 표시를 단다.
    async def go():
        p = CtxPlanner([([{"op": "click", "x": 100, "y": 100, "expect_name": "저장"}, STOP("했어요")], "")])
        brain, mac = await setup(p, confirm="allow", caps=NEW_CAPS, names_at=["저장"])
        got = await control_task({"type": "task", "text": MARK})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert len(mac.confirms) == 1 and f["ok"] and _clicks(mac)[0].get("guard_ok") is True


# ---- FIX_namelessguard_2: 전에 묻던 결제·삭제·저장은 계속 묻기 ----
INCIDENT = ["저장", "새 재생목록", "+ 새 재생목록", "만들기"]   # 2026-12-28 13:03 사고에서 모델이 말한 이름
ROLES5 = ["button", "link", "other", None, "unread"]


def _found(name, role):
    return ("", "unread") if role == "unread" else (name, role)


def _new_app_asks(name, role, said=MARK, label="click: click", found=None, expect=True):
    """새 앱(read_name) 길에서 처음 누르기가 확인 창으로 가는가: 브레인 관문이 미리 묻거나, 의심 표시 → strict_guard 가 묻는다."""
    it = {"op": "click", "x": 10, "y": 10, **({"expect_name": name} if expect else {})}
    parts = _split_by_gate([it], [label], 0.0, "windows", said, read_name=True)
    if any(g for _, g in parts):
        return True
    sent = [x for c, _ in parts for x in c][0]
    fn, fr = _found(found if found is not None else name, role)
    if sent.get("_guard_strict"):
        old_cat, exp = sent["_guard_strict"]
        return safety.strict_guard(fn, fr, exp, said, old_cat) is not None
    if sent.get("_guard_ok"):
        return False
    return bool(fn) and safety.name_guard(fn, said, fr if fr in ("button", "link", "other") else None) is not None


@pytest.mark.parametrize("name", INCIDENT)
@pytest.mark.parametrize("role", ROLES5)
def test_incident_replay_first_click_is_confirmed(name, role):
    assert _new_app_asks(name, role), (name, role)


LABELS7 = ["결제하기 버튼", "구매 확정", "주문 완료 버튼 누르기", "계정 삭제", "파일 영구 삭제", "삭제 확인", "Place order"]


@pytest.mark.parametrize("label", LABELS7)
@pytest.mark.parametrize("role", ROLES5)
def test_chatgpt_labels_still_asked(label, role):
    # ChatGPT 모드: label 이 이름이다. 앱이 못 읽었을 때·다른 이름(「오시는 길」)을 읽었을 때도 묻는다.
    assert _new_app_asks(label, role, label=label, expect=False)
    assert _new_app_asks(label, role, label=label, expect=False, found="오시는 길")


@pytest.mark.parametrize("key", ["brief_buttons", "new_buttons"])
@pytest.mark.parametrize("unread", [False, True])
def test_old_app_asked_buttons_are_asked_on_new_app(key, unread):
    # 두 목록의 단추 전부: 옛 앱이 묻던 것은 새 앱에서도 묻는다(앱이 목록의 종류로 읽을 때, 못 읽을 때)
    missed = []
    for n, r in CASES[key]:
        if not _gate(n, read_name=False):
            continue   # 옛 앱이 묻지 않던 이름
        role = "unread" if unread else ROLE[r]
        if role == "link" and n == "구독":
            continue   # 유튜브 옆 메뉴(단 하나의 예외)
        if not _new_app_asks(n, role):
            missed.append(n)
    assert missed == [], missed


def _gate(name, read_name):
    it = {"op": "click", "x": 10, "y": 10, "expect_name": name}
    return [g[0] for _, g in _split_by_gate([it], ["click: click"], 0.0, "windows", MARK, read_name=read_name) if g]


@pytest.mark.parametrize("role", ["link", "other", None])
def test_titles_still_not_asked_two_or_less(role):
    asked = [n for k in ("brief_content", "new_content") for n in CASES[k] if _new_app_asks(n, role)]
    assert len(asked) <= 2, asked


def test_pay_title_same_as_said_is_not_asked_but_short_is():
    t = "아이폰 결제 안 될 때 해결법 총정리 영상"
    assert safety.strict_guard(t, "link", t, MARK, "pay") is None
    assert safety.strict_guard("결제", "link", t, MARK, "pay") == "pay"          # 다른 이름(단추 꼴)을 읽음
    assert safety.strict_guard("", "unread", t, MARK, "pay") == "pay"
    assert safety.strict_guard("저장", "other", "저장", "이 영상 저장해 줘", "account") is None


def test_strict_click_end_to_end_unread_asks_with_model_name():
    async def go():
        p = CtxPlanner([([{"op": "click", "x": 100, "y": 100, "expect_name": "아이폰 결제 안 될 때 해결법 총정리 영상"}, STOP("틀었어요")], "")])
        brain, mac = await setup(p, confirm="deny", caps=NEW_CAPS, names_at=[])
        got = await control_task({"type": "task", "text": MARK})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    sent = [i for m in mac.action_msgs for i in m["items"] if i["op"] == "click"]
    assert sent and sent[0].get("guard_strict") is True and not any(k.startswith("_") for k in sent[0])
    assert len(mac.confirms) == 1 and "결제 안 될 때" in mac.confirms[0]["text"] and _clicks(mac) == []
    assert f["error"] == "confirm denied: pay"


def test_strict_click_title_read_same_is_clicked():
    t = "아이폰 결제 안 될 때 해결법 총정리 영상"
    async def go():
        p = CtxPlanner([([{"op": "click", "x": 100, "y": 100, "expect_name": t}, STOP("틀었어요")], "")])
        brain, mac = await setup(p, confirm="deny", caps=NEW_CAPS, names_at=[(t, "link")])
        got = await control_task({"type": "task", "text": MARK})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert mac.confirms == [] and f["ok"] and len(_clicks(mac)) == 1 and _clicks(mac)[0].get("guard_ok") is True
