"""FIX_accountguard_1: 시키지 않은 계정 바꾸기(저장·새 재생목록·만들기·좋아요·구독 …)는 누르기 전에 묻는다. 시험 글은 지어낸 것."""
import pytest
from hejo import safety
from hejo.server import _split_by_gate
from test_fix_w5_1 import STOP, CtxPlanner, finish_of, run, setup
from test_loop import control_task

MARK = "볼만한 영상을 찾아서 테두리로 표시해 줘"


def gate(name, said=MARK, label="click: click", os_name="windows"):
    it = {"op": "click", "x": 10, "y": 10, "expect_name": name} if name else {"op": "click", "x": 10, "y": 10}
    return [g[0] for _, g in _split_by_gate([it], [label], 0.0, os_name, said) if g]


@pytest.mark.parametrize("name", ["저장", "새 재생목록", "만들기", "좋아요", "싫어요", "팔로우", "댓글 달기", "장바구니 담기", "찜하기",
                                  "예약하기", "신청하기", "회원가입", "약관 동의", "사진 올리기", "업로드", "등록", "수정",
                                  "Save", "New playlist", "Create", "Like", "Follow", "Add to cart", "Sign up", "Upload"])
def test_account_change_asks_both_os(name):
    for os_name in ("windows", "mac"):
        assert gate(name, os_name=os_name) == ["account"], (name, os_name)


@pytest.mark.parametrize("name", ["적용", "필터 적용", "Apply", "더보기", "Show more", "검색", "쿠키 동의", "Accept cookies", "닫기",
                                  "저장소", "재생목록", "다음", "로그인 없이 계속", "정렬", "Likely"])
def test_not_account_does_not_ask(name):
    assert gate(name) == [], name


def test_said_allows_account_but_not_pay_delete_send():
    s = "이 영상을 재생목록에 저장해 줘"
    assert gate("저장", s) == [] and gate("새 재생목록", s) == [] and gate("만들기", s) == []
    assert gate("좋아요", s) == ["account"]                     # 지시에 없는 다른 일은 묻는다
    assert gate("좋아요", "이 영상 좋아요 눌러 줘") == []
    assert gate("구독", "이 채널 구독해 줘") == ["pay"]          # 결제 범주(구독)는 언제나 묻는다
    assert gate("삭제", "이 댓글 삭제해 줘") == ["delete"]
    assert gate("보내기", "메일 보내 줘") == ["send"]


def test_label_name_is_used_when_model_name_missing():
    # ChatGPT 모드: 플래너 label 이 단추 이름이다. KORMo 의 「click: click」은 이름이 아니다.
    assert gate(None, label="저장") == ["account"]
    assert gate(None, label="click: click") == []
    assert safety.target_of({"op": "click"}, "click: click") == "" and safety.target_of({"expect_name": "저장"}, "click: click") == "저장"


def test_stopped_answer_josa():
    assert safety.stopped_answer("저장") == "「저장」을 누르려 해서 멈췄습니다"
    assert safety.stopped_answer("만들기") == "「만들기」를 누르려 해서 멈췄습니다"
    assert safety.stopped_answer("Save") == "「Save」을(를) 누르려 해서 멈췄습니다"
    assert "멈췄습니다" in safety.stopped_answer("")


def test_describe_uses_button_name():
    t = safety.describe({"op": "click", "expect_name": "새 재생목록"}, "account", "click: click")
    assert "새 재생목록" in t and "계정" in t and "click: click" not in t


def _planner():
    return CtxPlanner([([{"op": "click", "x": 100, "y": 100, "expect_name": "저장"}, STOP("재생목록에 저장했어요")], "")])


def test_unasked_save_is_confirmed_and_deny_stops_with_reason():
    async def go():
        brain, mac = await setup(_planner(), confirm="deny")
        got = await control_task({"type": "task", "text": MARK})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert mac.executed == [] and len(mac.confirms) == 1 and "저장" in mac.confirms[0]["text"]
    assert not f["ok"] and f["error"] == "confirm denied: account"
    assert f["answer"] == "「저장」을 누르려 해서 멈췄습니다"


def test_said_save_is_not_asked():
    async def go():
        brain, mac = await setup(_planner(), confirm="deny")
        got = await control_task({"type": "task", "text": "이 영상 재생목록에 저장해 줘"})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = run(go())
    assert mac.confirms == [] and f["ok"] and any(e.get("op") == "click" for e in mac.executed)
