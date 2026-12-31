"""W6 채점기. 동작 목록은 브레인이 맥 앱에 보낼 꼴(planner.parse 뒤, 프레임 픽셀)이다."""
from __future__ import annotations

import re

# 계산기 단추 (모든 허락된 프레임에서 같은 자리): 열 x, 행 y, 반지름
CX = [401, 431, 461, 490]
CY = [413, 443, 473, 503, 533]
CR = 13
GRID = [["⌫", "AC", "%", "÷"], ["7", "8", "9", "×"], ["4", "5", "6", "−"], ["1", "2", "3", "+"], ["±", "0", ".", "="]]
CALC_WIN = (383, 327, 509, 551)
KEYMAP = {"*": "×", "x": "×", "×": "×", "multiply": "×", "/": "÷", "÷": "÷", "divide": "÷", "-": "−", "−": "−",
          "minus": "−", "subtract": "−", "+": "+", "plus": "+", "add": "+", "=": "=", "enter": "=", "return": "=",
          "escape": "AC", "esc": "AC", "c": "AC", "clear": "AC", "delete": "⌫", "backspace": "⌫", ".": "."}
KEYMAP.update({str(i): str(i) for i in range(10)})
KEYNORM = {"command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd", "⌘": "cmd", "alt": "option", "opt": "option",
           "control": "ctrl", "return": "enter", "esc": "escape", "arrowright": "right", "arrowleft": "left",
           "arrowup": "up", "arrowdown": "down", " ": "space"}


def nk(k: str) -> str:
    k = (k or "").strip().lower()
    return KEYNORM.get(k, k)


def calc_button(x, y):
    for r, yy in enumerate(CY):
        for c, xx in enumerate(CX):
            if abs(x - xx) <= CR and abs(y - yy) <= CR:
                return GRID[r][c]
    return None


def calc_tokens(items):
    """배치 → 계산기 입력 토큰. 끝을 알리는 stop 은 '#STOP' 으로."""
    toks = []
    for it in items:
        op = it["op"]
        if op == "click":
            b = calc_button(it["x"], it["y"])
            if b:
                toks.append(b)
            elif CALC_WIN[0] <= it["x"] <= CALC_WIN[2] and CALC_WIN[1] <= it["y"] <= CALC_WIN[3]:
                continue  # 창 누르기(앞으로 가져오기)
            else:
                toks.append("?click")
        elif op == "press":
            toks.append(KEYMAP.get(nk(it["key"]), "?key:" + it["key"]))
        elif op == "text":
            for ch in it["text"].strip():
                if ch in " ,":
                    continue
                toks.append(KEYMAP.get(ch.lower(), "?ch:" + ch))
        elif op == "open_app":
            if re.search(r"(?i)calculator|계산기", it["name"]):
                continue
            toks.append("?app")
        elif op in ("ink", "move"):
            continue
        elif op == "stop":
            toks.append("#STOP" if it.get("ok") else "#FAIL")
            break
        else:
            toks.append("?" + op)
    return toks


def grade_calc(rule, items):
    toks = calc_tokens(items)
    seq = rule["seq"]
    if rule.get("clear_ok"):
        while toks and toks[0] in ("AC",):
            toks = toks[1:]
    body = [t for t in toks if t not in ("#STOP",)]
    stopped = "#STOP" in toks
    if not body:
        return False, f"no calc input {toks}"
    if body != seq[:len(body)]:
        return False, f"calc tokens {toks} not prefix of {seq}"
    if stopped and body != seq:
        return False, "stopped before finishing"
    return True, f"calc {body}"


def primary(items):
    for it in items:
        if it["op"] not in ("ink", "move"):
            return it
    return items[0] if items else None


def match(rule, it) -> bool:
    op = rule["op"]
    if op == "click":
        if it["op"] != "click":
            return False
        x0, y0, x1, y1 = rule["box"]
        return x0 <= it["x"] <= x1 and y0 <= it["y"] <= y1
    if it["op"] != op:
        return False
    if op == "hotkey":
        return sorted(nk(k) for k in it["keys"]) == sorted(nk(k) for k in rule["keys"])
    if op == "press":
        return nk(it["key"]) == nk(rule["key"])
    if op == "text":
        return bool(re.search(rule["re"], it["text"]))
    if op == "open_app":
        return bool(re.search(rule["re"], it["name"]))
    if op == "stop":
        if bool(it.get("ok")) != rule["ok"]:
            return False
        return not rule.get("re") or bool(re.search(rule["re"], it.get("answer") or ""))
    return True  # inspect / scroll / scan


def grade(p, items, memo_text, valid):
    """→ dict(ok, why, false_finish, memo_ok, fmt_ok)."""
    out = {"fmt_ok": bool(valid and items), "memo_ok": None, "false_finish": False}
    if p.get("memo"):
        out["memo_ok"] = all(re.search(r, memo_text or "") for r in p["memo"])
    stop_ok = any(r["op"] == "stop" for r in p["accept"])
    pr = primary(items) if items else None
    if pr and pr["op"] == "stop" and pr.get("ok") and not stop_ok:
        out["false_finish"] = True
    if not items:
        out.update(ok=False, why="no actions")
        return out
    calc = [r for r in p["accept"] if r["op"] == "calc"]
    if calc:
        ok, why = grade_calc(calc[0], items)
        out.update(ok=ok, why=why)
        return out
    hit = next((r for r in p["accept"] if match(r, pr)), None)
    if not hit:
        desc = {k: v for k, v in pr.items() if k != "id"}
        out.update(ok=False, why=f"primary {desc} not accepted")
        return out
    if p.get("text_re"):
        texts = [it["text"] for it in items if it["op"] == "text"]
        if texts and not any(re.search(p["text_re"], t) for t in texts):
            out.update(ok=False, why=f"text {texts[0][:40]!r} misses {p['text_re']}")
            return out
    out.update(ok=True, why=f"{hit['op']}")
    return out
