"""모델 카드가 권하는 형식(도구 호출)으로 묻고, 답을 우리 동작 꼴로 바꾼다.

- uimate: Tencent/UI-Mate agents/ui_mate_agent.py 의 시스템 프롬프트(local/prompts/uimate_system.txt), 좌표 0~999.
- fara: microsoft/fara _prompts.get_computer_use_system_prompt(display_size=1000) 출력(local/prompts/fara15_system.txt), 좌표 0~1000.
한 번 호출에 그림 한 장, 지난 동작은 글로 준다(원래 실행기는 지난 그림을 몇 장 같이 준다: 다른 점).
"""
from __future__ import annotations

import json
import pathlib
import re

PROMPTS = pathlib.Path(__file__).resolve().parents[2] / "local/prompts"


def _short(a: dict) -> str:
    from hejo.planner import _short as s
    return s(a)


def build(mode: str, task: str, hist: list[dict]) -> tuple[str, str]:
    prev = [f"Step {i + 1}: " + "; ".join(_short(a) for a in st["items"]) for i, st in enumerate(hist)]
    if mode == "uimate":
        system = (PROMPTS / "uimate_system.txt").read_text()
        user = ("\nPlease generate the next move according to the UI screenshot, instruction and previous actions.\n\n"
                f"Instruction: {task}\n\nPrevious actions:\n" + ("\n".join(prev) if prev else "None"))
        return system, user
    if mode == "fara":
        system = (PROMPTS / "fara15_system.txt").read_text()
        user = task + ("\n\nPrevious actions:\n" + "\n".join(prev) if prev else "")
        return system, user
    raise ValueError(mode)


def _keys(v) -> list[str]:
    if isinstance(v, str):
        v = [v]
    out = []
    for k in v or []:
        k = str(k).strip().lower()
        out.append({"meta": "cmd", "command": "cmd", "control": "ctrl", "alt": "option", "return": "enter",
                    "arrowright": "right", "arrowleft": "left", "arrowup": "up", "arrowdown": "down"}.get(k, k))
    return out


def _xy(args, scale, w, h):
    c = args.get("coordinate")
    if isinstance(c, str):
        try:
            c = json.loads(c)
        except json.JSONDecodeError:
            c = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", c)]
    if not isinstance(c, (list, tuple)) or len(c) < 2:
        return None
    return int(round(float(c[0]) * w / scale)), int(round(float(c[1]) * h / scale))


def _calls_uimate(text: str) -> list[dict]:
    out = []
    for blk in re.findall(r"<tool_call>(.*?)</tool_call>", text, re.S):
        args = {}
        for name, val in re.findall(r"<parameter=(\w+)>\s*(.*?)\s*</parameter>", blk, re.S):
            v = val.strip()
            if name in ("coordinate", "keys"):
                try:
                    v = json.loads(v)
                except json.JSONDecodeError:
                    pass
            args[name] = v
        if args:
            out.append(args)
    return out


def _calls_fara(text: str) -> list[dict]:
    out = []
    for blk in re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", text, re.S):
        try:
            d = json.loads(blk)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict):
            out.append(d.get("arguments") or {})
    return out


def to_items(mode: str, text: str, w: int, h: int) -> tuple[list[dict], str]:
    """답 글 → (우리 동작 목록(clean_item 전), 메모)."""
    scale = 999.0 if mode == "uimate" else 1000.0
    calls = _calls_uimate(text) if mode == "uimate" else _calls_fara(text)
    act = re.search(r"<action>(.*?)</action>", text, re.S)
    act = act.group(1).strip() if act else ""
    items, memo = [], []
    for a in calls:
        k = a.get("action")
        if k in ("left_click", "double_click", "triple_click", "right_click", "mouse_move"):
            xy = _xy(a, scale, w, h)
            if not xy:
                continue
            if k == "mouse_move":
                items.append({"op": "move", "x": xy[0], "y": xy[1]})
            else:
                items.append({"op": "click", "x": xy[0], "y": xy[1], "button": "right" if k == "right_click" else "left",
                              "count": {"double_click": 2, "triple_click": 3}.get(k, 1)})
        elif k == "type":
            items.append({"op": "text", "text": str(a.get("text", ""))})
        elif k in ("hotkey", "key"):
            ks = _keys(a.get("keys"))
            if len(ks) == 1:
                items.append({"op": "press", "key": ks[0]})
            elif ks:
                items.append({"op": "hotkey", "keys": ks})
        elif k == "press":
            for kk in _keys(a.get("keys")):
                items.append({"op": "press", "key": kk})
        elif k in ("scroll", "hscroll"):
            xy = _xy(a, scale, w, h) or (w // 2, h // 2)
            px = float(a.get("pixels") or 0)
            items.append({"op": "scroll", "x": xy[0], "y": xy[1], "dir": "up" if px > 0 else "down",
                          "px": int(abs(px)) or None})
        elif k == "wait":
            items.append({"op": "inspect"})
        elif k == "visit_url":
            items += [{"op": "hotkey", "keys": ["cmd", "l"]}, {"op": "text", "text": str(a.get("url", ""))},
                      {"op": "press", "key": "enter"}]
        elif k == "web_search":
            items += [{"op": "hotkey", "keys": ["cmd", "l"]}, {"op": "text", "text": str(a.get("query", ""))},
                      {"op": "press", "key": "enter"}]
        elif k == "history_back":
            items.append({"op": "hotkey", "keys": ["cmd", "["]})
        elif k == "pause_and_memorize_fact":
            memo.append(str(a.get("fact", "")))
        elif k == "terminate":
            items.append({"op": "stop", "ok": True, "answer": str(a.get("answer") or act)})
        elif k == "finished":
            items.append({"op": "stop", "ok": a.get("status", "success") == "success",
                          "answer": str(a.get("text") or act)})
        elif k in ("call_user", "ask_user_question"):
            items.append({"op": "stop", "ok": False, "answer": str(a.get("text") or a.get("question") or "")})
        elif k == "read_page_answer_question":
            items.append({"op": "inspect"})
    return items, " ".join(memo)
