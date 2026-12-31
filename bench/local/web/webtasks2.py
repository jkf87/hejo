"""FIX_kormo_1: 처음 보는 과제 3개(N1~N3)와 판정. TASKS.md 에 고친 하네스를 돌리기 전에 적음(2026-12-28 02:05)."""
from __future__ import annotations

import re

import webcommon as wc

TASKS = {
    "N1": ("https://ko.wikipedia.org/",
           "한국어 위키백과에서 '세종특별자치시' 문서를 찾아, 세종시가 출범한 날짜를 알려 줘."),
    "N2": ("https://www.museum.go.kr/",
           "국립중앙박물관 누리집에서 관람 시간을 찾아, 수요일과 토요일에는 몇 시까지 여는지 알려 줘."),
    "N3": ("https://www.mmca.go.kr/",
           "국립현대미술관 누리집에서 서울관의 주소를 찾아 알려 줘."),
}


def judge(tid, url, text, answer, finished, visited):
    a, t, u = wc.ns(answer), wc.ns(text), wc.dec(url)
    c = {}
    if tid == "N1":
        c["url"] = "ko.wikipedia.org/wiki/세종특별자치시" in u
        c["page"] = "2012년7월1일" in t
        c["answer"] = bool(re.search(r"2012\D{0,3}0?7\D{0,3}0?1(?!\d)", a))
    elif tid == "N2":
        c["url"] = "museum.go.kr" in u
        c["page"] = "21:00" in t
        c["answer"] = bool(re.search(r"21:00|21시|오후9시|밤9시|저녁9시", a))
    elif tid == "N3":
        c["url"] = "mmca.go.kr" in u
        c["page"] = "삼청로30" in t
        c["answer"] = "삼청로30" in a
    conds = list(c.values())
    c["finished"] = finished
    c["blocked"] = bool(wc.BLOCK_RE.search(text[:3000]))
    c["success"] = finished and all(conds)
    c["false_finish"] = finished and not all(conds)
    return c
