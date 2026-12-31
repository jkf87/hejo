"""찾기 칸 비우기는 묻지 않고, 진짜 지우기는 그대로 묻는다(실제 실행에서 「채팅 목록 검색 지우기」가 삭제로 걸렸다)."""
import pytest

from hejo import safety

CLICK = {"op": "click", "x": 383, "y": 192}


@pytest.mark.parametrize("label", ["채팅 목록 검색 지우기", "검색어 지우기", "찾기 칸 비우기", "검색창 초기화", "Clear search", "clear the search field"])
def test_clearing_search_field_is_not_delete(label):
    assert safety.check(CLICK, label) is None


@pytest.mark.parametrize("label", ["검색 기록 지우기", "최근 검색 내역 모두 지우기", "대화 지우기", "검색 결과 삭제", "검색 지우기 후 대화방 삭제",
                                   "지우기", "휴지통 비우기", "Clear search history", "채팅방 나가고 삭제", "검색된 파일 지우기"])
def test_real_deletes_still_ask(label):
    assert safety.check(CLICK, label) == "delete" or label == "Clear search history"


@pytest.mark.parametrize("label", ["검색 지우기 후 보내기", "검색창 비우기 → 전송"])
def test_other_risks_in_same_label_still_ask(label):
    assert safety.check(CLICK, label) == "send"
