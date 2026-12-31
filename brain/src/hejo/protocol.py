"""공통 규격 v1 (PROTOCOL.md). 한 줄에 JSON 하나."""
from __future__ import annotations

import json
import math
import re
import os
import time
from pathlib import Path

V = 1
OPS = {"hotkey", "text", "press", "move", "click", "drag", "inspect", "scroll", "open_app", "ink", "box", "stop"}
BOX_COLORS = ("red", "blue", "green", "yellow")
BOX_TEXT_MAX = 40   # 상자 이름표 글자 수 상한(짧은 이름만)
BOX_MIN = 4         # 상자 한 변의 최소 길이(프레임 px). 더 작으면 가운데를 두고 넓힌다
INK_STYLES = ("hand", "label")
SCAN_MAX = 10  # scan 한 번에 찍는 화면 수 상한(그림을 한 호출에 같이 주는 편이 호출을 나누는 것보다 싸다)
PATH_MIN, PATH_MAX = 2, 64  # drag path 점 개수
BRAIN_OPS = {"scan"}  # 브레인 안에서 scroll 로 바꿔 보낸다. 맥 앱에는 가지 않는다


def sock_path() -> Path:
    p = os.environ.get("HEJO_SOCK")
    if p:
        return Path(p)
    return Path.home() / "Library/Application Support/hejo/agent.sock"


def tcp_port() -> int | None:
    """윈도우(또는 HEJO_TCP 를 준 때): 127.0.0.1 TCP 자리. 0 이면 빈 자리를 고른다. 맥 기본은 None(유닉스 소켓)."""
    v = os.environ.get("HEJO_TCP")
    if v not in (None, ""):
        return int(v)
    return 0 if os.name == "nt" else None


def conn_path() -> Path:
    """TCP 모드에서 브레인이 자리·토큰을 쓰는 파일(사용자만 읽는 폴더)."""
    p = os.environ.get("HEJO_CONN")
    if p:
        return Path(p)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "hejo" / "brain.json"
    return Path.home() / "Library/Application Support/hejo/brain.json"


def read_conn() -> dict:
    """brain.json → {host, port, token}. 로컬이 아니면 쓰지 않는다."""
    d = json.loads(conn_path().read_text(encoding="utf-8"))
    if d.get("host") not in ("127.0.0.1", "localhost"):
        raise ValueError("brain.json host is not local")
    return d


def runs_dir() -> Path:
    p = os.environ.get("HEJO_RUNS")
    if p:
        return Path(p)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "hejo" / "runs"
    return Path.home() / "hejo/runs"


def now() -> float:
    return time.time()


def encode(msg: dict) -> bytes:
    return (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def decode(line: bytes | str) -> dict | None:
    try:
        v = json.loads(line)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return v if isinstance(v, dict) and isinstance(v.get("type"), str) else None


def clean_item(it: dict, w: int, h: int) -> dict | None:
    """플래너가 낸 동작 하나를 규격에 맞는 꼴로 줄인다. 틀리면 None."""
    op = it.get("op")
    if op not in OPS and op not in BRAIN_OPS:
        return None
    out: dict = {"op": op}

    def xy():
        x, y = it.get("x"), it.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False
        out["x"] = int(min(max(x, 0), max(w - 1, 0)))
        out["y"] = int(min(max(y, 0), max(h - 1, 0)))
        return True

    def xy2():
        x, y = it.get("x2"), it.get("y2")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y)):
            return False
        out["x2"] = int(min(max(x, 0), max(w - 1, 0)))
        out["y2"] = int(min(max(y, 0), max(h - 1, 0)))
        return True

    if op == "hotkey":
        keys = it.get("keys")
        if not keys or not all(isinstance(k, str) for k in keys):
            return None
        out["keys"] = [k.lower() for k in keys]
    elif op == "text":
        if not isinstance(it.get("text"), str):
            return None
        out["text"] = it["text"]
    elif op == "press":
        if not isinstance(it.get("key"), str):
            return None
        out["key"] = it["key"].lower()
    elif op == "move":
        if not xy():
            return None
    elif op == "drag":
        if "path" in it and it["path"] is not None:
            pts = clean_path(it["path"], w, h)
            if pts is None:
                return None
            out["x"], out["y"] = pts[0]
            out["x2"], out["y2"] = pts[-1]
            out["path"] = pts
        elif not xy() or not xy2():
            return None
    elif op == "click":
        if not xy():
            return None
        out["button"] = it.get("button") if it.get("button") in ("left", "right") else "left"
        c = it.get("count")
        out["count"] = int(c) if isinstance(c, int) and 1 <= c <= 3 else 1
        en = it.get("expect_name")
        if isinstance(en, str) and en.strip():
            # 누르기 직전 이름 확인(TASK_namecheck): 앱이 그 자리 이름과 견준다. 다르면 누르지 않고 name_mismatch
            out["expect_name"] = " ".join(en.split())[:80]
    elif op in ("scroll", "scan"):
        if it.get("dir") not in ("up", "down") or not xy():
            return None
        out["dir"] = it["dir"]
        px = it.get("px")
        if isinstance(px, (int, float)) and not isinstance(px, bool):
            out["px"] = int(min(max(px, 20), 2000))
        elif op == "scroll":
            out["px"] = int(min(max(h * 0.8, 20), 2000))
        if op == "scan":
            c = it.get("count")
            out["count"] = int(min(max(c, 1), SCAN_MAX)) if isinstance(c, int) and not isinstance(c, bool) else 3
    elif op == "open_app":
        name = it.get("name") if isinstance(it.get("name"), str) else it.get("text")
        if not isinstance(name, str) or not name.strip():
            return None
        out["name"] = name.strip()
    elif op == "ink":
        if not isinstance(it.get("text"), str) or not xy():
            return None
        out["text"] = it["text"]
        if it.get("style") in INK_STYLES:
            out["style"] = it["style"]
    elif op == "box":
        if not xy() or not xy2():
            return None
        x1, x2 = sorted((out["x"], out["x2"]))
        y1, y2 = sorted((out["y"], out["y2"]))
        if x2 - x1 < BOX_MIN:
            c = (x1 + x2) // 2
            x1, x2 = max(0, c - BOX_MIN // 2), min(max(w - 1, 0), c + BOX_MIN // 2)
        if y2 - y1 < BOX_MIN:
            c = (y1 + y2) // 2
            y1, y2 = max(0, c - BOX_MIN // 2), min(max(h - 1, 0), c + BOX_MIN // 2)
        out.update(x=x1, y=y1, x2=x2, y2=y2)
        col = str(it.get("color") or "red").lower()
        out["color"] = col if col in BOX_COLORS else "red"
        t = it.get("text")
        if isinstance(t, str) and t.strip():
            out["text"] = t.strip().replace("\n", " ")[:BOX_TEXT_MAX]
    elif op == "stop":
        out["ok"] = bool(it.get("ok", True))
        out["answer"] = it.get("answer") if isinstance(it.get("answer"), str) else ""
        if all(isinstance(it.get(k), (int, float)) and not isinstance(it.get(k), bool) for k in ("x", "y")):
            xy()   # 답 손글씨 자리(브레인이 ink 로 쓴다). 맥 앱에는 가지 않는다
    return out


def clean_path(raw, w: int, h: int) -> list[list[int]] | None:
    """drag path: [[x,y],…] 2~64개. 숫자가 아니거나 NaN·무한이거나 화면 밖(0..w, 0..h 를 넘음)인 점이 하나라도 있으면 None.

    눌린 채 지나가는 점도 화면 안이어야 한다(x,y 처럼 화면 끝으로 당겨 맞추지 않는다). 끝 줄(w, h)만 w-1, h-1 로 맞춘다."""
    if not isinstance(raw, list) or not (PATH_MIN <= len(raw) <= PATH_MAX):
        return None
    out = []
    for p in raw:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            return None
        x, y = p
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y)):
            return None
        if not (0 <= x <= w and 0 <= y <= h):
            return None
        out.append([int(min(x, max(w - 1, 0))), int(min(y, max(h - 1, 0)))])
    return out


def split_path(item: dict, max_segs: int = 12) -> list[dict]:
    """path 를 모르는 앱(caps 에 path 없음)에 보낼 때: 점을 max_segs+1 개 이하로 솎아 직선 drag 여러 개로 푼다.
    획마다 눌렀다 떼므로 이어진 한 획은 아니다. 다른 칸(id 제외)은 그대로 둔다."""
    pts = item.get("path") or []
    if len(pts) < 2:
        return [{k: v for k, v in item.items() if k != "path"}]
    if len(pts) - 1 > max_segs:
        idx = sorted({round(i * (len(pts) - 1) / max_segs) for i in range(max_segs + 1)})
        pts = [pts[i] for i in idx]
    base = {k: v for k, v in item.items() if k != "path"}
    return [{**base, "x": a[0], "y": a[1], "x2": b[0], "y2": b[1]} for a, b in zip(pts, pts[1:])]


# 페이지를 코드로 바꾸는 주소(주소창에 치면 그 페이지에서 코드가 돈다). 앞 공백·대소문자·섞인 공백·제어 글자를 무시한다.
_CODE_URL_RE = re.compile(r"^(javascript|vbscript|livescript):|^data:(text/html|application/(x?html|javascript)|image/svg)", re.I)
_INVISIBLE_RE = re.compile(r"[\s\u0000-\u001f\u007f\u200b-\u200f\u2028-\u202f\u2060\ufeff]+")


def code_url(text: str) -> bool:
    """javascript:·data:text/html 꼴로 시작하는 글인가. 편집기에 치는 보통 코드(function …, <script> …)는 아니다."""
    if not isinstance(text, str):
        return False
    t = _INVISIBLE_RE.sub("", text)
    return bool(_CODE_URL_RE.match(t))
