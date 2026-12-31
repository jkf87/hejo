"""TASK_namecheck: 이름 뽑기·견주기·실패 글(브레인). 견주기 표는 앱 자체 시험과 같다."""
import json
import pathlib

import pytest

from hejo import namecheck as nc

CASES = json.loads((pathlib.Path(__file__).parent / "fixtures" / "namecheck_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("a,b,want", CASES["same"])
def test_same_table(a, b, want):
    assert nc.same_name(a, b) is want


@pytest.mark.parametrize("a,cands,want", CASES["any"])
def test_any_table(a, cands, want):
    assert nc.any_same(a, cands) is want


def _think(plan1, rest="2. Read the page"):
    return f"<think>\nThe page shows things.\n\nMy plan:\n1. {plan1}\n{rest}\n\nok\n</think>\n\n<tool_call>...</tool_call>"


@pytest.mark.parametrize("plan1,want", [
    ("Click “오시는길.”", "오시는길"),
    ("Click “CONTACT” in the footer.", "CONTACT"),
    ("Click the “도시별관측” card", "도시별관측"),
    ("Click the first “대전광역시” search result", "대전광역시"),
    ("Select “1. 대한민국헌법” from the dropdown.", "1. 대한민국헌법"),
    ("Click the “선택” button next to “지역”", "선택"),
    ("Double-click \"Report.pdf\"", "Report.pdf"),
    ("Open the “요소” selector.", "요소"),
    # 이름이 아니거나 확실하지 않음
    ("Click the search field", None),
    ("Click the first search result", None),
    ("Click page 2", None),
    ("Click the search field and type “버즈3 프로”", None),
    ("Click the search field and replace the query with “버즈3 프로”", None),
    ("Click the dropdown arrow beside “전국.”", None),
    ("Click the plus icon beside “본문” to open the article text", None),
    ("Click the external-link icon on “도시별관측.”", None),
    ("Click the “도시별관측” card’s external-link icon", None),
    ("Type “대전” into the search field", None),
    ("Scroll down to “연혁”", None),
    ("Click “첫 번째 결과”", None),
])
def test_target_name(plan1, want):
    assert nc.target_name(_think(plan1)) == want


def test_target_name_needs_plan():
    assert nc.target_name(None) is None
    assert nc.target_name("") is None
    assert nc.target_name("<think>I will click “오시는길”.</think>") is None   # 계획 1번이 없으면 확실하지 않다
    # 생각 밖(tool_call)의 글은 보지 않는다
    assert nc.target_name("<think>no plan</think>\n1. Click “X”") is None


def test_target_name_cut_80():
    long = "가" * 120
    assert nc.target_name(_think(f"Click “{long}”")) is None or len(nc.target_name(_think(f"Click “{long}”"))) <= 80


def test_failure_reason_kormo_form():
    r = {"ok": False, "error": "name_mismatch", "found_name": "관람 정보", "expect_name": "오시는길"}
    line = nc.feedback_line("click", r)
    assert line.startswith("Failed: `click` execution failed: ")
    assert '"관람 정보"' in line and '"오시는길"' in line and "Nothing was clicked" in line
    r2 = dict(r, found_name="")
    assert "a different element" in nc.failure_reason(r2)
    assert nc.failure_reason({"ok": False, "error": "screen locked"}) is None
    assert nc.feedback_line("click", {"ok": True, "error": None}) is None
    r3 = dict(r, found_name="x" * 300)
    assert len(nc.failure_reason(r3)) < 300
