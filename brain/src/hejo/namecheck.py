"""누르기 직전 이름 확인(TASK_namecheck). 브레인 쪽: 생각 글에서 누를 대상 이름 뽑기 · 이름 견주기 · 실패 글.

풀 CUA 다. 누를 곳은 모델이 정하고 앱은 그 자리 이름이 맞는지만 본다. 이름이 다르면 누르지 않고
`name_mismatch` 로 돌려준다(앱 Executor). 여기 규칙은 앱 NameCheck.swift 와 같다.
같은 예시 표(brain/tests/fixtures/namecheck_cases.json)로 양쪽을 시험한다.

- target_name(think): KORMo 생각(<think>)의 계획 1번이 「Click “X”」 꼴일 때만 X. 확실하지 않으면 None.
- same_name(expect, found): True(같음) · False(분명히 다름) · None(못 읽음).
- failure_reason(result): 앱 결과의 name_mismatch 를 모델이 읽을 글로. KORMo 실패 피드백
  `Failed: \\`{tool}\\` execution failed: {reason}` 의 {reason} 자리에 넣는다.
"""
from __future__ import annotations

import re
import unicodedata

NAME_MAX = 80          # 앱이 돌려주는 이름 길이 상한, expect_name 상한
MIN_CONTAIN = 2        # 한 쪽이 다른 쪽을 품을 때, 품기는 쪽의 글자 수 하한(정규화 뒤)
MISMATCH = "name_mismatch"

_QUOTES = "\"'“”‘’「」『』《》〈〉«»`"
_QUOTED = re.compile(r"[“\"「『‘']([^”\"」』’'\n]{1,80})[”\"」』’']")
# 계획 줄: "1. Click …" / "1) Click …"
_PLAN_ONE = re.compile(r"^\s*1[.)]\s+(.+)$", re.M)
_VERB = re.compile(r"^(?:double[- ]click|click|tap|press|select|open|choose)\b", re.I)
# 따옴표 앞에 이 말이 있으면 따옴표 안은 누를 대상이 아니다(입력할 글·다른 기준점).
_NOT_TARGET_BEFORE = re.compile(
    r"\b(?:and|then|type|types|typing|enter|enters|search(?:es)? for|with|replace|next to|near|beside|below|above|"
    r"under|in the|inside|within|for|from|after|before|to find|to read|on|of|icon|arrow)\b", re.I)
# 따옴표 뒤가 소유격(“X”’s icon)이면 X 의 일부를 누른다: 이름이 아니다.
_POSSESSIVE_AFTER = re.compile(r"^\s*(?:[\w\-]+\s*)?[’']s\b")
# 이름이 아닌 말(「첫 번째 검색 결과」 같은 자리 설명)
_GENERIC = re.compile(r"^(?:first|second|third|last|top|next|previous|this|that|the)\b|^(?:첫|두|세|마지막)\s*번째", re.I)


def _cut_think(text: str) -> str:
    if not text:
        return ""
    t = text.split("</think>")[0]
    return t.split("<think>")[-1]


def target_name(think: str | None) -> str | None:
    """이번에 누를 대상 이름. 계획 1번이 누르기이고, 그 대상이 따옴표로 적혀 있을 때만 돌려준다."""
    t = _cut_think(think or "")
    m = _PLAN_ONE.search(t)
    if not m:
        return None
    line = m.group(1).strip()
    if not _VERB.match(line):
        return None
    q = _QUOTED.search(line)
    if not q:
        return None
    before = line[_VERB.match(line).end():q.start()]
    if _NOT_TARGET_BEFORE.search(before) or _POSSESSIVE_AFTER.match(line[q.end():]):
        return None
    name = q.group(1).strip().rstrip(".,;:!?。、").strip()
    if not name or _GENERIC.search(name) or len(norm(name)) < 1:
        return None
    return name[:NAME_MAX]


def norm(s: str | None) -> str:
    """견주기용: NFKC, 소문자, 공백·따옴표·문장 부호·기호를 뺀다(글자·숫자만 남긴다)."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s).lower()
    return "".join(ch for ch in s if unicodedata.category(ch)[0] in "LN")


def same_name(expect: str | None, found: str | None) -> bool | None:
    """True: 같음(같거나 한 쪽이 다른 쪽을 품음). False: 분명히 다름. None: 한 쪽이라도 비었음(못 읽음)."""
    a, b = norm(expect), norm(found)
    if not a or not b:
        return None
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= MIN_CONTAIN and short in long_


def any_same(expect: str | None, candidates) -> bool | None:
    """여러 후보(요소·부모·안쪽 글) 중 하나라도 같으면 True. 읽은 후보가 있는데 모두 다르면 False. 읽은 것이 없으면 None."""
    seen = False
    for c in candidates or ():
        v = same_name(expect, c)
        if v is True:
            return True
        if v is False:
            seen = True
    return False if seen else None


def _clip(s, n=NAME_MAX) -> str:
    s = " ".join(str(s or "").split())
    return s[:n]


def failure_reason(result: dict | None) -> str | None:
    """앱 결과가 name_mismatch 면 모델에 돌려줄 까닭 글(영어, KORMo 학습 피드백과 같은 말투). 아니면 None.
    쓰는 곳: f"Failed: `{tool}` execution failed: {failure_reason(r)}"."""
    if not isinstance(result, dict) or result.get("error") != MISMATCH:
        return None
    found = _clip(result.get("found_name"))
    want = _clip(result.get("expect_name"))
    where = f' "{found}"' if found else " a different element"
    return (f'the element at that point is{where}, not "{want}". Nothing was clicked. '
            f"Look at the screenshot again and click the element that is really \"{want}\".")


def feedback_line(tool: str, result: dict | None) -> str | None:
    """KORMo 실패 피드백 한 줄. name_mismatch 가 아니면 None."""
    r = failure_reason(result)
    return None if r is None else f"Failed: `{tool}` execution failed: {r}"
