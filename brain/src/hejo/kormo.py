"""KORMo-Web-9B 플래너(로컬 모드, 기본은 브라우저 일 전용). TASK_kormolive.

형식: 제작자 HARNESS.md 그대로(시스템 지시문·도구 22개·전체 기록·그림은 마지막 한 장·생각 켬·0~1000 좌표).
서버: llama.cpp llama-server. 기본은 /v1/chat/completions. na2는 틀을 펼친 글을 /completion 으로 보낸다. 그래야
「그림까지 먼저 읽힌 앞부분」을 그대로 이어 쓸 수 있다(서버 체크포인트가 없어도 앞부분이 같으면 다시 읽지 않는다).

미리 하기(LIVE_CONTRACT): prefetch(frame) · prepare(text, frame) · drop_prepared(). 기본은 ga(순서 지킴 + prepare).
na2 는 웹 과제에서 성공이 떨어져 버렸다(12번 중 5번, TASK_kormolive_DONE.md). 시험용으로만 남긴다(HEJO_KORMO_LIVE=na2):
- na2 = 첫 메시지를 「관찰(그림) → <user_request>」 순서로 보낸다. 키를 누르면 그림까지 미리 읽고(prefetch),
  도중 글이 오면 그 글로 판단까지 미리 한다(prepare). 최종 글·화면이 같으면 미리 한 판단을 쓴다.
- ga = 학습 순서(지시 → 그림). prefetch 는 하지 않고 prepare 만 한다(글이 같을 때만 쓴다).
미리 한 판단은 돌려주기만 한다. 실행은 브레인이 키를 뗀 뒤 plan() 결과로 한다.

브라우저: ctx["browser"](또는 set_browser) = {"rect":[x,y,w,h], "url":"",
"tabs":[{"title":"","url":"","active":true}], "front":true} (프레임 픽셀).
ctx["front_rect"]는 맨 앞 일반 창에서 이 프레임에 보이는 부분 [x,y,w,h] (선택, 프레임 픽셀).
HEJO_KORMO_DESK=1이면 앞에 쓸 수 있는 웹 영역이 없는 걸음에만 전체 화면을 본다.
켜는 법: HEJO_BACKEND=openai HEJO_PLANNER=kormo (또는 모델 이름에 kormo).
"""
from __future__ import annotations

import base64
import http.client
import io
import json
import logging
import os
import pathlib
import re
import socket
import struct
import threading
import time
import urllib.parse

from . import namecheck
from .protocol import clean_item

ONLY_BROWSER = "지금 로컬 모드는 브라우저 일만 할 수 있습니다"
PAGE_WAITS = (1.5, 4.0)   # 웹 내용 자리가 비었을 때 다시 보기 전에 쉬는 시간(초). 셋째에는 끝낸다(브레인 repeat_stop 3 보다 먼저)
BROWSER_UNREAD = "브라우저 화면 정보를 읽지 못했습니다"   # 브라우저는 앞에 있는데 앱이 시간 안에 못 읽음(browser.error)
TERMINAL = {"finished", "fail", "EXIT"}
SAME_FRAME_DIFF = 0.003   # 줄인 흑백(160x90)에서 밝기 차이 24 넘는 점이 0.3% 미만이면 같은 화면(kormo_fast 와 같은 기준)
LOOPCUT_NOTICE = "The last three repeated actions left the screen unchanged; try a different approach."
ENDCHECK_NOTICE = ("Review the fresh screenshot against the original request below, including every part of it. "
                   "If it is complete, call `finished` again with your answer; otherwise take the next action needed. "
                   "For a request to read or report information, verify the answer against what is visible.")
SCROLL_STILL = ("The `scroll` action did not move the visible content. "
                "You may already be at the end, or you can use `hover` to choose a scrollable area first.")
SAMPLING = {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "repeat_penalty": 1.0, "presence_penalty": 0}
PLACEHOLDER = "The request is given after the observation."


def _assets_dir() -> pathlib.Path:
    # 기본은 패키지에 같이 든 사본(assets/kormo, Apache-2.0). 원본과 같은지는 test_kormo 가 본다.
    return pathlib.Path(os.environ.get("HEJO_KORMO_ASSETS") or pathlib.Path(__file__).parent / "assets/kormo")


def load_assets(d: pathlib.Path | None = None):
    d = d or _assets_dir()
    system = (d / "system_prompt.md").read_text(encoding="utf-8").strip()
    tools = json.loads((d / "tools.json").read_text(encoding="utf-8"))
    return system, tools


# ---------------------------------------------------------------- 그림
def _frame_image(frame):
    """frame: 경로(str/Path) · 앱 프레임 dict(jpeg_b64 또는 path) · PIL 그림 · 바이트."""
    from PIL import Image
    if frame is None:
        return None
    if isinstance(frame, Image.Image):
        return frame.convert("RGB")
    if isinstance(frame, (bytes, bytearray)):
        return Image.open(io.BytesIO(frame)).convert("RGB")
    if isinstance(frame, dict):
        if frame.get("jpeg_b64"):
            return Image.open(io.BytesIO(base64.b64decode(frame["jpeg_b64"]))).convert("RGB")
        if frame.get("path"):
            return Image.open(frame["path"]).convert("RGB")
        return None
    if isinstance(frame, (list, tuple)):
        return _frame_image(frame[-1]) if frame else None
    return Image.open(str(frame)).convert("RGB")


def _frame_seq(frame):
    if isinstance(frame, dict) and frame.get("seq") is not None:
        return ("seq", frame["seq"])
    if isinstance(frame, (str, pathlib.Path)):
        return ("path", str(frame))
    return None


def _small(im):
    return im.convert("L").resize((160, 90)) if im is not None else None


def _diff_mask(a, b):
    from PIL import ImageChops
    return ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)


def frame_diff(a, b) -> float:
    if a is None or b is None:
        return 1.0
    d = _diff_mask(a, b)
    return sum(1 for v in d.get_flattened_data() if v) / (160 * 90)


# ---------------------------------------------------------------- 같은 자리 헛누르기 고리
LOOP_NEAR = 30       # 같은 자리: 첫 누른 자리에서 이 픽셀 안(프레임 픽셀)
LOOP_NOTE_AT = 4     # 이 번째에 그 걸음의 관찰 글에 영어 한 문장을 더한다
LOOP_STOP_AT = 8     # 이 번째에 멈춘다(ok=false)
LOOP_GLOBAL = 0.05   # 줄인 흑백(160x90) 전체에서 밝기 차이 24 넘는 점이 이 비율 아래면 「화면 그대로」(광고·커서 깜박임 견딤)
LOOP_LOCAL = 0.004   # 누른 자리 둘레 창에서 바뀐 점 비율이 이 이하면 「누른 자리 그대로」(체크·수량·펼치기는 여기서 걸러진다)
LOOP_WIN = 64        # 누른 자리 둘레 창의 반지름(잘린 그림 픽셀)
LOOP_KINDS = {"click", "double_click", "right_click", "focus", "type"}
LOOP_NOTICE = ("Note: you have pressed this same spot several times and the screen did not change. "
               "Another window may be covering the page: close it, or use a different way instead of pressing here again.")
LOOP_STOPPED = "같은 자리를 여러 번 눌러도 화면이 바뀌지 않아 멈췄습니다"


def _local_changed(g0, g1, pos, win=LOOP_WIN) -> bool:
    """누른 자리(잘린 그림 좌표) 둘레 창이 눈에 띄게 바뀌었나. 그림이 없거나 자리가 밖이면 False(전체 비교만 쓴다)."""
    if g0 is None or g1 is None or g0.size != g1.size or pos is None:
        return False
    x, y = int(pos[0]), int(pos[1])
    box = (max(0, x - win), max(0, y - win), min(g0.width, x + win), min(g0.height, y + win))
    if box[2] <= box[0] or box[3] <= box[1]:
        return False
    d = _diff_mask(g0.crop(box), g1.crop(box))
    return d.histogram()[255] / ((box[2] - box[0]) * (box[3] - box[1])) > LOOP_LOCAL


class LoopGuard:
    """같은 자리(30px 안)를 누르기·초점·치기로 이어 가는데 화면이 그대로인 횟수를 센다. 모델 없이 도는 순수 규칙.
    화면이 바뀌거나, 주소·탭이 바뀌거나, 다른 종류 동작(스크롤·키·이동…)을 하거나, 동작이 실패하면 0으로 돌린다."""

    def __init__(self):
        self.anchor, self.n = None, 0

    def reset(self):
        self.anchor, self.n = None, 0

    def observe(self, act, url0, url1, tabs0, tabs1, g0, g1, s0, s1, origin=(0, 0)) -> int:
        """act: (종류, (x, y) 프레임 픽셀) 또는 None. g: 잘린 흑백 그림, s: 줄인 흑백 그림. 돌려주는 값: 지금까지 센 횟수."""
        if act is None or act[0] not in LOOP_KINDS or act[1] is None or url0 != url1 or tabs0 != tabs1:
            self.reset()
            return 0
        pos = act[1]
        if frame_diff(s0, s1) >= LOOP_GLOBAL or _local_changed(g0, g1, (pos[0] - origin[0], pos[1] - origin[1])):
            self.reset()
            return 0
        if self.anchor is None or abs(pos[0] - self.anchor[0]) > LOOP_NEAR or abs(pos[1] - self.anchor[1]) > LOOP_NEAR:
            self.anchor, self.n = pos, 0
        self.n += 1
        return self.n


class RepeatGuard:
    """Three consecutive identical, successful actions with no meaningful pixel change."""

    def __init__(self):
        self.key, self.anchor, self.n = None, None, 0

    def observe(self, pending, pointer, prev, gray, small, origin, same_view, failed, desktop=False, os_name="mac"):
        if not pending or prev is None or failed or not same_view:
            self.__init__()
            return 0
        name, args, _ = pending[0]
        pos = pointer if name in LOOP_KINDS - {"type"} else None
        if name == "scroll":
            key = (name, (args.get("scroll_dy", 0) > 0) - (args.get("scroll_dy", 0) < 0))
        else:
            rest = {k: v for k, v in args.items() if pos is None or k not in ("x", "y")}
            key = (name, json.dumps(rest, sort_keys=True, ensure_ascii=False))
        if key != self.key or (pos is not None and (self.anchor is None or
                max(abs(pos[i] - self.anchor[i]) for i in (0, 1)) > LOOP_NEAR)):
            self.key, self.anchor, self.n = key, pos, 0
        if prev[0].size != gray.size:
            self.n = 0
            return 0
        if frame_diff(prev[1], small) >= LOOP_GLOBAL:
            self.n = 0
            return 0
        mask = _diff_mask(prev[0], gray)
        # Only desktop system-panel corners are clock regions. Web content is
        # never masked. Remove the clock first so clock + caret can blink together.
        if desktop:
            top = os_name == "mac"
            clock_box = (max(0, gray.width - 200), 0 if top else max(0, gray.height - 48),
                         gray.width, min(48, gray.height) if top else gray.height)
            clock_diff = mask.crop(clock_box).getbbox()
            if clock_diff and clock_diff[2] - clock_diff[0] <= 168:
                mask.paste(0, clock_box)
        box = mask.getbbox()
        if box:
            x0, y0, x1, y1 = box
            caret = x1 - x0 <= 3 and y1 - y0 <= 32
            if not caret:
                # Keep original-resolution changes: a single glyph/checkbox matters,
                # even when the downsampled global difference is almost zero.
                self.n = 0
                return 0
        self.n += 1
        return self.n


def crop_web(im, browser):
    """화면 전체 프레임에서 웹 내용 자리만 자른다. 돌려주는 값: (잘린 그림, (x0, y0)). rect 가 이상하면 None."""
    r = (browser or {}).get("rect")
    if not r or len(r) != 4:
        return None
    x, y, w, h = (int(round(float(v))) for v in r)
    x, y = max(0, x), max(0, y)
    w, h = min(w, im.width - x), min(h, im.height - y)
    if w < 50 or h < 50:
        return None
    return im.crop((x, y, x + w, y + h)), (x, y)


def desk_view(im, browser):
    """데스크톱 모드의 (전송 그림, 원래 영역, 원점, 유효한 웹 정보). 웹은 축소하지 않는다."""
    from PIL import Image
    if isinstance(browser, dict) and browser.get("front", True) and isinstance(browser.get("rect"), (list, tuple)):
        try:
            web = crop_web(im, browser)
        except (ValueError, TypeError, OverflowError):
            web = None  # 앱이 보낸 rect 수치가 잘못된 경우도 전체 화면으로 본다.
        if web is not None:
            crop, origin = web
            return crop, crop, origin, browser
    sent = im
    long_side = max(im.size)
    if long_side > 1920:
        size = tuple(max(1, round(n * 1920 / long_side)) for n in im.size)
        sent = im.resize(size, Image.Resampling.LANCZOS)
    return sent, im, (0, 0), None


def png_b64(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def to_frame_xy(nx, ny, size, origin):
    """0~1000 좌표(잘린 그림 기준) → 프레임 픽셀."""
    w, h = size
    return int(round(origin[0] + float(nx) / 1000 * w)), int(round(origin[1] + float(ny) / 1000 * h))


def _scroll_rect(ctx):
    """굴릴 곳과 전후 비교할 영역을 같은 프레임 픽셀로 고른다. 웹은 현재 페이지가 우선이다."""
    ox, oy = ctx["origin"]
    w, h = ctx["size"]
    view = (ox, oy, w, h)
    browser = ctx.get("browser")
    web = browser.get("rect") if isinstance(browser, dict) and browser.get("front", True) else None
    r = web or ctx.get("front_rect")
    if not isinstance(r, (tuple, list)) or len(r) != 4 or not all(type(v) in (int, float) for v in r):
        return view
    try:
        x, y, rw, rh = map(round, r)
    except (ValueError, OverflowError):  # NaN, inf
        return view
    if web:  # 윈도우의 웹 영역은 모니터 경계를 넘어갈 수 있다.
        right, bottom = min(ox + w, x + rw), min(oy + h, y + rh)
        x, y = max(ox, x), max(oy, y)
        rw, rh = right - x, bottom - y
    if rw < 50 or rh < 50 or x < ox or y < oy or x + rw > ox + w or y + rh > oy + h:
        return view
    return x, y, rw, rh


def _scroll_target(ctx):
    """(굴릴 지점, 비교할 영역). 같은 창에서 연속해 굴릴 때는 명시한 hover 지점을 유지한다."""
    rect = _scroll_rect(ctx)
    x, y, w, h = rect
    if ctx.get("last_action") == "hover" and ctx.get("pointer"):
        hx, hy = ctx["pointer"]
        ox, oy = ctx["origin"]
        if ox <= hx < ox + ctx["size"][0] and oy <= hy < oy + ctx["size"][1]:
            if not (x <= hx < x + w and y <= hy < y + h):
                rect = (ox, oy, *ctx["size"])  # 앞 창 밖이면 대상 창을 모르므로 화면 전체를 비교한다.
            return (hx, hy), rect
    return (x + w // 2, y + h // 2), rect


def _scroll_view(ctx, browser, w, h):
    """동일한 창·탭의 동일한 영역만 비교한다. 프레임 번호나 탭 읽기 지연은 제외한다."""
    def rect(r):
        return tuple(r) if isinstance(r, (list, tuple)) else None

    web = None
    if isinstance(browser, dict) and browser.get("front", True):
        tabs = browser.get("tabs") or []
        active = tuple((i, tab.get("id"), tab.get("url"), tab.get("title"))
                       for i, tab in enumerate(tabs) if isinstance(tab, dict) and tab.get("active"))
        web = (rect(browser.get("rect")), browser.get("url"), len(tabs), active)
    return (w, h, ctx.get("screen_gen"), ctx.get("display_id"), ctx.get("front_id"),
            rect(ctx.get("front_rect")), web)


def _scroll_sample(rect, origin, gray):
    """직전 스크롤의 대상만 비교한다. 현재 화면에서 같은 영역을 볼 수 없으면 비교하지 않는다."""
    x, y, w, h = rect
    x, y = x - origin[0], y - origin[1]
    if x < 0 or y < 0 or x + w > gray.width or y + h > gray.height:
        return None
    if (w, h) == gray.size:
        return gray
    return gray.crop((x, y, x + w, y + h))


def _scroll_moved(before, after) -> bool | None:
    """원래 해상도에서 비교한다. False만 정지로 알리고 True만 복귀량에 넣는다."""
    from PIL import ImageChops
    if before is None or after is None or before.size != after.size:
        return None
    mask = _diff_mask(before, after)
    box = mask.getbbox()
    if box is None:
        return False
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    local = width <= 168 and height <= 48  # 시계·커서·작은 툴팁
    if local and (width <= 40 or height < 8):
        return False
    if not local:
        rows = sum(mask.getprojection()[1])
        changed = mask.histogram()[255]
        if width > 24 and (rows >= 48 or changed >= 1024):
            return True
        if changed <= 64:
            return False
    # 몇 줄만 움직이면 바뀐 행이 적고 전후 글줄이 겹칠 수 있다. 같은 가로 범위에서
    # 밝아진 부분과 어두워진 부분의 위·아래 끝이 모두 한 방향으로 치우쳤는지 본다.
    a, b = before.crop(box), after.crop(box)
    light = ImageChops.subtract(b, a).point(lambda v: 255 if v > 24 else 0).getbbox()
    dark = ImageChops.subtract(a, b).point(lambda v: 255 if v > 24 else 0).getbbox()
    if light and dark:
        overlap = min(light[2], dark[2]) - max(light[0], dark[0])
        top, bottom = light[1] - dark[1], light[3] - dark[3]
        if overlap >= 32 and (min(top, bottom) >= 5 or max(top, bottom) <= -5):
            return True
        if overlap >= 32 and top * bottom > 0:
            return None
    return False if local else None


# ---------------------------------------------------------------- 도구 → 앱 동작
_KEY = {"enter": "enter", "return": "enter", "escape": "escape", "esc": "escape", "tab": "tab", "backspace": "backspace",
        "delete": "delete", "space": "space", " ": "space", "arrowdown": "down", "arrowup": "up", "arrowleft": "left",
        "arrowright": "right", "down": "down", "up": "up", "left": "left", "right": "right", "pagedown": "pagedown",
        "pageup": "pageup", "home": "home", "end": "end", "control": "ctrl", "ctrl": "ctrl", "meta": "cmd",
        "command": "cmd", "cmd": "cmd", "alt": "alt", "option": "alt", "shift": "shift"}
_MAC_CMD_LETTERS = set("acvxzyflrtw")   # 리눅스 Ctrl+글자 편집·브라우저 키를 맥에서는 Cmd 로 바꾼다


def _keys(keys, os_name):
    ks = [_KEY.get(str(k).lower(), str(k).lower()) for k in keys]
    if os_name == "mac" and "ctrl" in ks and len(ks) == 2:
        other = [k for k in ks if k != "ctrl"][0]
        if other in _MAC_CMD_LETTERS:
            ks = ["cmd", other]
    if os_name != "mac":
        ks = ["ctrl" if k == "cmd" else k for k in ks]
    return ks


def tool_to_items(name, a, ctx):
    """KORMo 도구 하나 → 앱 동작 목록. 바꿀 수 없으면 (None, 실패 글).
    ctx: size(잘린 그림 w,h), origin(프레임 기준 x0,y0), os, pointer(프레임 좌표), last_action, browser, front_rect."""
    mod = "cmd" if ctx.get("os", "mac") == "mac" else "ctrl"
    mac = ctx.get("os", "mac") == "mac"

    def xy(kx="x", ky="y"):
        return to_frame_xy(a[kx], a[ky], ctx["size"], ctx["origin"])

    if name in ("click", "double_click", "right_click", "focus"):
        x, y = xy()
        return [{"op": "click", "x": x, "y": y, "button": "right" if name == "right_click" else "left",
                 "count": 2 if name == "double_click" else 1}], None
    if name == "hover":
        x, y = xy()
        return [{"op": "move", "x": x, "y": y}], None
    if name == "drag":
        (x, y), (x2, y2) = xy(), xy("x2", "y2")
        return [{"op": "drag", "x": x, "y": y, "x2": x2, "y2": y2}], None
    if name == "type":
        return [{"op": "text", "text": str(a.get("text", ""))}], None
    if name == "clear":
        return [{"op": "hotkey", "keys": [mod, "a"]}, {"op": "press", "key": "backspace"}], None
    if name == "hotkey":
        ks = _keys(a.get("keys") or [], ctx.get("os", "mac"))
        if not ks:
            return None, "no keys"
        return ([{"op": "press", "key": ks[0]}] if len(ks) == 1 else [{"op": "hotkey", "keys": ks}]), None
    if name == "scroll":
        dy, dx = a.get("scroll_dy", 0) or 0, a.get("scroll_dx", 0) or 0
        if not dy:
            return None, "horizontal scrolling is not available here" if dx else "scroll_dy is 0"
        (px, py), _ = _scroll_target(ctx)
        return [{"op": "scroll", "x": px, "y": py, "dir": "down" if dy > 0 else "up", "px": abs(int(dy))}], None
    if name == "wait":
        return [{"op": "inspect"}], None
    if name == "goto":
        url = str(a.get("url", "")).strip()
        if not url:
            return None, "empty url"
        return [{"op": "hotkey", "keys": [mod, "l"]}, {"op": "text", "text": url}, {"op": "press", "key": "enter"}], None
    if name in ("go_back", "go_forward"):
        if mac:
            return [{"op": "hotkey", "keys": [mod, "[" if name == "go_back" else "]"]}], None
        return [{"op": "hotkey", "keys": ["alt", "left" if name == "go_back" else "right"]}], None
    if name == "new_tab":
        return [{"op": "hotkey", "keys": [mod, "t"]}], None
    if name == "close_tab":
        return [{"op": "hotkey", "keys": [mod, "w"]}], None
    if name == "switch_tab":
        i = a.get("index")
        if not isinstance(i, int) or not 0 <= i <= 7:
            return None, f"tab index {i} cannot be selected here (tabs 0-7 only)"
        return [{"op": "hotkey", "keys": [mod, str(i + 1)]}], None
    if name == "upload":
        return None, "file upload is not available in this app"
    if name == "finished":
        return [{"op": "stop", "ok": True, "answer": str(a.get("answer", "") or "")}], None
    if name == "fail":
        return [{"op": "stop", "ok": False, "answer": str(a.get("answer", "") or "")}], None
    if name == "EXIT":
        return [{"op": "stop", "ok": False, "answer": ""}], None
    if name == "unknown":
        return None, "unknown"
    return None, f"unknown tool {name}"


# ---------------------------------------------------------------- 형식
def parse_call(text: str, spec: dict):
    body = re.sub(r"^.*</think>", "", text, flags=re.S)
    calls = re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", body, re.S)
    if len(calls) != 1:
        raise ValueError("exactly one tool call required")
    m = re.fullmatch(r"<function=([^>\s]+)>\s*(.*?)\s*</function>", calls[0], re.S)
    if not m or m[1] not in spec:
        raise ValueError("malformed or unknown tool call")
    name, props, args = m[1], spec[m[1]].get("properties", {}), {}
    for key, value in re.findall(r"<parameter=([^>\s]+)>\n?(.*?)\n?</parameter>", m[2], re.S):
        if props.get(key, {}).get("type") == "string":
            args[key] = value
        else:
            try:
                args[key] = json.loads(value)
            except json.JSONDecodeError as e:
                raise ValueError(f"bad value for {key}") from e
    missing = [k for k in spec[name].get("required", []) if k not in args]
    if missing:
        raise ValueError(f"missing args {missing}")
    return name, args


def _dec(u: str) -> str:
    try:
        return urllib.parse.unquote(u or "")
    except Exception:  # noqa: BLE001
        return u or ""


def observation_text(browser, size, with_image=True):
    tabs = (browser or {}).get("tabs") or [{"url": (browser or {}).get("url", ""), "active": True}]
    cur = next((i for i, t in enumerate(tabs) if t.get("active")), 0)
    url = _dec((browser or {}).get("url") or tabs[cur].get("url", ""))
    lines = ["<observation>", f"screen size: {size[0]} x {size[1]}", f"Current tab: {cur}", "Available tabs:"]
    for i, t in enumerate(tabs):
        lines.append(f"- Tab {i}{' (active)' if i == cur else ''}: {_dec(t.get('url') or t.get('title', ''))[:300]}")
    lines += ["", f"url: {url[:300]}"]
    return "\n".join(lines) + ("\nscreenshot:\n" if with_image else "\n</observation>")


IMG = "@@KORMO_IMG@@"   # 틀을 펼칠 때 그림 자리(서버 media_marker 로 바꾼다)


# ---------------------------------------------------------------- 서버 요청
def _hard_close(resp, conn):
    for o in (resp, conn):
        try:
            if o is not None:
                o.close()
        except Exception:  # noqa: BLE001
            pass


def _read_chat_stream(r):
    """채팅 주소 흘려 받기 → (제작자 XML 꼴 글, timings). 생각은 reasoning_content, 도구 호출은 tool_calls 로 온다."""
    content, reason, calls, timings = [], [], {}, {}
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        d = json.loads(data)
        if d.get("timings"):
            timings = d["timings"]
        for ch in d.get("choices") or []:
            dl = ch.get("delta") or {}
            content.append(dl.get("content") or "")
            reason.append(dl.get("reasoning_content") or "")
            for tc in dl.get("tool_calls") or []:
                c = calls.setdefault(tc.get("index", 0), {"name": "", "args": ""})
                fn = tc.get("function") or {}
                c["name"] += fn.get("name") or ""
                c["args"] += fn.get("arguments") or ""
    text, rc = "".join(content), "".join(reason)
    if rc and "</think>" not in text:
        text = f"<think>\n{rc}\n</think>\n\n{text}"
    if calls and "<tool_call>" not in text:
        for _, c in sorted(calls.items()):
            try:
                args = json.loads(c["args"] or "{}")
            except json.JSONDecodeError:
                args = {}
            ps = "".join(f"<parameter={k}>\n{v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}\n</parameter>\n"
                         for k, v in args.items())
            text += f"\n\n<tool_call>\n<function={c['name']}>\n{ps}</function>\n</tool_call>"
    return text, timings


class _Call:
    """뒤에서 도는 /completion 요청 하나. 흘려 받기라 cancel() 로 끊으면 서버도 생성을 멈춘다."""

    def __init__(self, host, port, body, timeout=300):
        self.body, self.text, self.timings, self.err, self.done = body, "", {}, None, threading.Event()
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = None
        self.conn, self.resp, self.cancelled, self.t0, self.t_end = None, None, False, time.monotonic(), None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self.conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
            chat = "messages" in self.body
            self.conn.request("POST", "/v1/chat/completions" if chat else "/completion", json.dumps(self.body),
                              {"Content-Type": "application/json"})
            self.sock = self.conn.sock      # getresponse() 뒤에는 conn.sock 이 None 이 된다(응답이 소켓을 가져감)
            if self.cancelled:
                self.cancel()
            r = self.resp = self.conn.getresponse()
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status}: {r.read()[:200]!r}")
            if not self.body.get("stream"):
                d = json.loads(r.read())
                self.text, self.timings = d.get("content", ""), d.get("timings") or {}
            elif chat:
                self.text, self.timings = _read_chat_stream(r)
            else:
                parts = []
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    d = json.loads(data)
                    parts.append(d.get("content") or "")
                    if d.get("timings"):
                        self.timings = d["timings"]
                    if d.get("stop"):
                        break
                self.text = "".join(parts)
        except Exception as e:  # noqa: BLE001
            self.err = e if not self.cancelled else RuntimeError("cancelled")
        finally:
            if self.cancelled:
                _hard_close(self.resp, self.conn)
            self.t_end = time.monotonic()
            self.done.set()

    def cancel(self):
        """연결을 RST 로 끊는다(SO_LINGER 0). 반만 닫으면 서버가 끊긴 줄 모르고 생성을 이어 간다."""
        self.cancelled = True
        sock = self.sock
        if sock is not None:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if self.done.is_set():
            _hard_close(self.resp, self.conn)

    def wait(self, timeout=None):
        self.done.wait(timeout)
        return self


_LIVE: dict = {}   # (host, port) → 미리 하기 상태. 브레인은 과제마다 플래너를 새로 만들므로 객체끼리 나눈다


class KormoPlanner:
    wants_browser = True   # 앱에 browser_info 를 청한다(실제 caps 는 cli.make_planner.wants_browser)
    verifies_scroll = True  # 브레인은 앱 ok 대신 다음 plan에서 확인한 스크롤만 복귀량에 넣는다.
    _live_states = _LIVE

    def __init__(self, model="KORMo-Web-9B", base_url=None, os_name="mac", live=None, max_tokens=4096, timeout=300,
                 assets=None, renderer=None, read=None):
        self.model, self.os_name, self.max_tokens, self.timeout = model, os_name, max_tokens, timeout
        base = (base_url or os.environ.get("HEJO_BASE_URL", "http://127.0.0.1:18080/v1")).rstrip("/")
        u = urllib.parse.urlparse(base)
        self.host, self.port = u.hostname or "127.0.0.1", u.port or 80
        self.live = (live or os.environ.get("HEJO_KORMO_LIVE", "ga")).lower()
        if self.live not in ("na2", "ga"):
            self.live = "ga"
        # ga 는 그림을 먼저 읽히지 않으므로 채팅 주소로 보낸다. na2 의 그림 미리 읽기는 펼친 글(/completion)이 있어야 듣는다.
        self.chat = self.live == "ga" and os.environ.get("HEJO_KORMO_CHAT", "1") != "0"
        self.desk = os.environ.get("HEJO_KORMO_DESK") == "1"
        self.loopcut = os.environ.get("HEJO_KORMO_LOOPCUT") == "1"
        self.endcheck = os.environ.get("HEJO_KORMO_ENDCHECK") == "1"
        self.read = os.environ.get("HEJO_KORMO_READ") == "1" if read is None else bool(read)
        if self.read:
            from .kormo_read import Reader
            self._reader = Reader("")
            self.read_stats, self.read_log = self._reader.stats, self._reader.log
            self._read_logged = False
        self._cancelled = threading.Event()
        self._active_call = None
        self.repeat_guard = RepeatGuard()
        self._check_answer = None
        self._request = ""
        self.harness_stats = {"loopcut_notices": 0, "endcheck_asked": 0, "endcheck_continued": 0}
        self._harness_logged = False
        self._after_loopcut = False
        self.harness_responses = {"loopcut": {}, "endcheck": {}}
        # 서버에 얹은 학습본(LoRA 0번)을 이 세기로 쓴다. 비어 있으면 요청에 아무것도 넣지 않는다(서버 기본 = 원본)
        lora = os.environ.get("HEJO_KORMO_LORA", "").strip()
        self.extra = {"lora": [{"id": 0, "scale": float(lora)}]} if lora else {}
        self.system, self.tools = assets or load_assets()
        self.spec = {t["function"]["name"]: t["function"]["parameters"] for t in self.tools}
        self._render_fn = renderer          # 시험용(가짜 서버). 없으면 서버 /apply-template
        self._marker = None
        self.browser = None                 # set_browser 로 넣거나 ctx["browser"]
        self.msgs: list[dict] = []          # 이 과제의 대화(그림 자리는 {"img": b64})
        self._waits, self._held = 0, None   # 페이지가 뜨기를 기다린 횟수, 그 앞 동작(결과를 아직 모델에 알리지 않음)
        self.pending: list[tuple] = []      # 지난 걸음: (도구 이름, 인자, 동작 수)
        self.pointer = None
        self.scroll_view = None
        self.confirmed_scroll = None
        self._scroll_hover = None
        self._scroll_before = None          # 직전 스크롤의 (프레임 영역, 흑백 그림, 정리한 앱 동작)
        self.last_url = ""
        self.guard = LoopGuard()            # 같은 자리 헛누르기 고리 찾기
        self._lg_act = None                 # 지난 걸음의 (종류, 프레임 좌표). 고리 찾기 대상이 아니면 None
        self._lg_prev = None                # 지난 걸음 화면: (잘린 흑백, 줄인 흑백, 탭 수)
        self.calls: list[dict] = []
        st = self._live_states.setdefault((self.host, self.port), {
            "lock": threading.Lock(), "pre": None, "spec": None,
            "stats": {"prefetch": 0, "prepare": 0, "hit": 0, "pre_hit": 0, "miss_text": 0, "miss_frame": 0, "dropped": 0}})
        self._st, self._lock, self.stats = st, st["lock"], st["stats"]

    # ------------------------------------------------ 바깥 정보
    def set_browser(self, info):
        self.browser = info

    def _browser(self, ctx):
        # ctx가 있는 호출은 그 프레임 정보만 쓴다. ctx 없이 set_browser를 쓰는 호출은 유지한다.
        return ctx.get("browser") if isinstance(ctx, dict) else self.browser

    def precheck_scroll(self, frame, screen_gen):
        """판단 중 대상이 바뀌면 취소하고, 그대로면 휠 직전의 그림으로 비교 기준을 갱신한다."""
        current = _scroll_view(
            {**frame, "screen_gen": screen_gen}, frame.get("browser"), frame.get("w"), frame.get("h"))
        if self.scroll_view != current:
            return False
        if self._scroll_before is not None:
            rect, _, item = self._scroll_before
            image = _frame_image(frame)
            if image is None:
                return False
            self._scroll_before = rect, _scroll_sample(rect, (0, 0), image.convert("L")), item
        return True

    # ------------------------------------------------ 틀 펼치기
    def _req(self, method, path, body=None, timeout=30):
        c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
            r = c.getresponse()
            data = r.read()
        except OSError as e:
            raise RuntimeError(f"KORMo 서버에 연결하지 못했습니다: {e}") from e
        finally:
            c.close()
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status} {path}: {data[:200]!r}")
        return json.loads(data)

    def _render(self, msgs):
        """대화 → (글, 그림 b64 목록). 그림 자리는 서버 media_marker."""
        imgs, plain = [], []
        for m in msgs:
            c = m["content"]
            if isinstance(c, list):
                s = ""
                for part in c:
                    if "img" in part:
                        imgs.append(part["img"]); s += IMG
                    else:
                        s += part["text"]
                c = s
            plain.append({"role": m["role"], "content": c})
        if self._render_fn is not None:
            prompt, marker = self._render_fn(plain, self.tools)
        else:
            if self._marker is None:
                self._marker = self._req("GET", "/props")["media_marker"]
            prompt = self._req("POST", "/apply-template", {"messages": plain, "tools": self.tools,
                                                           "chat_template_kwargs": {"enable_thinking": True}})["prompt"]
            marker = self._marker
        return prompt.replace(IMG, marker), imgs, marker

    def _chat_messages(self, msgs):
        out = []
        for m in msgs:
            c = m["content"]
            if isinstance(c, list):
                c = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + p["img"]}} if "img" in p
                     else {"type": "text", "text": p["text"]} for p in c]
            out.append({"role": m["role"], "content": c})
        return out

    def _body(self, msgs, prefix_only=False, stream=True):
        if self.chat and not prefix_only:
            # 채팅 주소: 서버가 메시지 경계에 체크포인트를 두어 걸음마다 다시 읽는 몫이 적다(FIX_kormolive_1)
            return {"model": self.model, "messages": self._chat_messages(msgs), "tools": self.tools, "tool_choice": "auto",
                    "max_tokens": self.max_tokens, "chat_template_kwargs": {"enable_thinking": True}, "stream": True,
                    "cache_prompt": True, **SAMPLING, **self.extra}
        prompt, imgs, marker = self._render(msgs)
        n = self.max_tokens
        if prefix_only:
            prompt, n = prompt[: prompt.rindex(marker) + len(marker)], 0
        return {"prompt": {"prompt_string": prompt, "multimodal_data": imgs}, "n_predict": n, "cache_prompt": True,
                "stream": stream, **SAMPLING, **self.extra}

    def _query(self):
        """현재 대화로 한 번 묻는다. 오프라인 학습 줄 변환기는 여기서 본문만 받아 간다."""
        if not (self.loopcut or self.endcheck):
            return _Call(self.host, self.port, self._body(self.msgs), self.timeout).wait(self.timeout + 5)
        if self._cancelled.is_set():
            raise RuntimeError("cancelled")
        return self._wait_call(_Call(self.host, self.port, self._body(self.msgs), self.timeout))

    def _wait_call(self, call):
        if not (self.loopcut or self.endcheck):
            return call.wait(self.timeout + 5)
        self._active_call = call
        try:
            if self._cancelled.is_set():
                call.cancel()
                raise RuntimeError("cancelled")
            result = call.wait(self.timeout + 5)
            if self._cancelled.is_set():
                raise RuntimeError("cancelled")
            return result
        finally:
            self._active_call = None

    def _read_query(self, body):
        """읽기 전용 요청. 시험 도구도 이 한 곳을 바꿔 쓸 수 있다."""
        if self._cancelled.is_set():
            raise RuntimeError("cancelled")
        started = time.monotonic()
        remaining = min(30, getattr(self, "deadline", float("inf")) - started)
        if remaining <= 0:
            raise RuntimeError("읽기 시간 초과")
        call = _Call(self.host, self.port, body, remaining)
        self._active_call = call
        try:
            until = started + remaining
            while not call.done.wait(min(.05, max(0, until-time.monotonic()))):
                if self._cancelled.is_set():
                    call.cancel()
                    raise RuntimeError("cancelled")
                if time.monotonic() >= until:
                    call.cancel()
                    raise RuntimeError("읽기 시간 초과")
            if self._cancelled.is_set():
                raise RuntimeError("cancelled")
            if call.err is not None:
                raise RuntimeError("읽기 서버 오류")
            return call.text
        finally:
            self._active_call = None
            spent = getattr(self, "ask_seconds", None)   # 시험 도구는 물음마다 걸린 초를 목록으로 모은다
            if isinstance(spent, list):
                spent.append(round(time.monotonic()-started, 3))
            elif spent is not None:
                self.ask_seconds += time.monotonic()-started

    def _read_ask(self, image, text, limit):
        content = ([{"type": "image_url", "image_url": {"url": "data:image/png;base64,"+png_b64(image)}}]
                   if image is not None else []) + [{"type": "text", "text": text}]
        return self._read_query({"model": self.model, "messages": [{"role": "user", "content": content}],
                                 "max_tokens": limit, "temperature": 0, "stream": True,
                                 "chat_template_kwargs": {"enable_thinking": False}, "cache_prompt": False, **self.extra})

    def _log_read(self):
        if self.read and not self._read_logged:
            logging.getLogger(__name__).warning("KORMo read %s", json.dumps(self.read_stats, sort_keys=True))
            self._read_logged = True

    # ------------------------------------------------ 관찰과 첫 메시지
    def _observation(self, browser, size):
        if self.desk and browser is None:
            return (f"<observation>\nscreen size: {size[0]} x {size[1]}\n"
                    f"screen: desktop ({self.os_name})\nscreenshot:\n")
        return observation_text(browser, size)

    def _first_user(self, text, png_b64, browser, size):
        obs = self._observation(browser, size)
        if self.live == "ga":
            head = f"<user_request>\n{text}\n</user_request>\n" + obs
            tail = "\n</observation>"
        else:
            head = obs
            tail = "\n</observation>" + (f"\n<user_request>\n{text}\n</user_request>" if text is not None else "")
        return {"role": "user", "content": [{"text": head}, {"img": png_b64}, {"text": tail}]}

    def _shot(self, frame, browser):
        """PNG, 전송 크기, 원점, 작은 흑백, 원본 영역 흑백, 이번 웹 정보(None이면 데스크톱)."""
        im = _frame_image(frame)
        if im is None:
            return None
        if self.desk:
            sent, crop, origin, browser = desk_view(im, browser)
        else:
            c = crop_web(im, browser)
            if c is None:
                return None
            crop, origin = c
            sent = crop
        return png_b64(sent), sent.size, origin, _small(crop), crop.convert("L"), browser

    @staticmethod
    def _usable(browser):
        return bool(browser) and browser.get("front", True) and browser.get("rect")

    # ------------------------------------------------ LIVE_CONTRACT
    def prefetch(self, frame, browser=None):
        """말하기 키를 누른 순간. na2 에서만 그림까지 미리 읽힌다. 바로 돌아오고 오류를 던지지 않는다."""
        try:
            if browser is None or (not self.desk and not browser):
                browser = self.browser
            if self.live != "na2" or (not self.desk and not self._usable(browser)):
                return
            shot = self._shot(frame, browser)
            if shot is None:
                return
            png, size, origin, small, gray, browser = shot
            msgs = [{"role": "system", "content": self.system}, self._first_user(None, png, browser, size)]
            body = self._body(msgs, prefix_only=True, stream=False)
            with self._lock:
                self._st["pre"] = {"seq": _frame_seq(frame), "small": small, "png": png, "size": size, "origin": origin,
                                   "view": self._view(browser, gray), "call": _Call(self.host, self.port, body, 60)}
                self.stats["prefetch"] += 1
        except Exception:  # noqa: BLE001
            return

    def prepare(self, text, frame, browser=None):
        """말하는 도중 받아쓴 글로 첫 판단을 미리 시작한다. 새 글로 다시 부르면 앞 것은 취소한다."""
        try:
            if browser is None or (not self.desk and not browser):
                browser = self.browser
            self.drop_prepared(keep_prefetch=True)
            if not text or not text.strip() or (not self.desk and not self._usable(browser)):
                return
            shot = self._shot(frame, browser)
            if shot is None:
                return
            png, size, origin, small, gray, browser = shot
            view = self._view(browser, gray)
            with self._lock:
                pre = self._st["pre"]
            if pre is not None and self._same_frame(pre, frame, small, view):
                png, size, origin, small = pre["png"], pre["size"], pre["origin"], pre["small"]   # 미리 읽은 그림을 그대로 쓴다
            first = self._first_user(text.strip(), png, browser, size)
            msgs = [{"role": "system", "content": self.system}, first]
            body = self._body(msgs)
            call = _Call(self.host, self.port, body, self.timeout)
            with self._lock:
                self._st["spec"] = {"text": _norm(text), "seq": _frame_seq(frame), "small": small, "call": call,
                                   "first": first, "size": size, "origin": origin, "browser": browser, "view": view}
                self.stats["prepare"] += 1
        except Exception:  # noqa: BLE001
            return

    def drop_prepared(self, keep_prefetch=False):
        with self._lock:
            sc, self._st["spec"] = self._st["spec"], None
            if not keep_prefetch:
                self._st["pre"] = None
        if sc is not None:
            sc["call"].cancel()
            self.stats["dropped"] += 1

    def _view(self, browser, gray):
        return (self.os_name, gray.size) if browser is None else None

    def _same_frame(self, cached, frame, small, view):
        # 같은 seq나 균일한 그림이라도 웹과 전체 화면의 좌표계는 서로 다르다.
        if cached["view"] != view:
            return False
        if cached["seq"] is not None and cached["seq"] == _frame_seq(frame):
            return True
        return frame_diff(cached["small"], small) < SAME_FRAME_DIFF

    # ------------------------------------------------ 본 판단
    def _feedback(self, history, browser, scroll_still=False):
        last = history[-1]
        res = list(last.results or [])
        fb = []
        k = 0
        for name, a, n in self.pending:
            rs = res[k:k + n]; k += n
            bad = next((r for r in rs if not r.get("ok", True)), None)
            if bad is not None:
                fb.append(namecheck.feedback_line(name, bad)
                          or f"Failed: `{name}` execution failed: {bad.get('error', 'action failed')}")
                continue
            if name in ("click", "double_click", "right_click", "hover", "focus"):
                fb.append(f"Succeed: `{name}` at ({a.get('x')}, {a.get('y')}) executed.")
            elif name == "type":
                fb.append(f'Succeed: `type` typed "{str(a.get("text", ""))[:200]}".')
            elif name == "scroll" and scroll_still:
                fb.append(SCROLL_STILL)
            elif name == "scroll":
                fb.append(f"Succeed: `scroll` by (dx={a.get('scroll_dx', 0)}, dy={a.get('scroll_dy')}) executed.")
            elif name == "hotkey":
                fb.append(f"Succeed: `hotkey` {a.get('keys')} executed.")
            elif name == "wait":
                fb.append(f"Succeed: waited {float(a.get('seconds', 1) or 1)} seconds.")
            elif name == "goto":
                fb.append(f"Succeed: `goto` navigated to {_dec((browser or {}).get('url') or a.get('url', ''))}.")
            else:
                fb.append(f"Succeed: `{name}` executed.")
        s = " ".join(fb) if fb else "No action executed."
        if self.desk and browser is None:
            return s
        url = _dec((browser or {}).get("url", ""))
        if fb and url and self.last_url and url != self.last_url and not s.startswith("Succeed: `goto`"):
            s += f" Page navigated to {url}."
        elif fb and self.pending and self.pending[-1][0].endswith("click"):
            s += " Note: no visible navigation or new tab detected."
        return s

    def _observe_scroll(self, step, origin, gray):
        """앱 실행 결과와 화면 변화를 함께 확인하고, 경고를 붙일 때만 True를 돌려준다."""
        if not step.results or not step.results[0].get("ok"):
            self._scroll_hover = None
            return False
        if self._scroll_before is None:
            return False
        rect, before, item = self._scroll_before
        moved = _scroll_moved(before, _scroll_sample(rect, origin, gray))
        if moved is True:
            self.confirmed_scroll = item
        else:
            self._scroll_hover = None
        return moved is False

    def _loop_count(self, history, browser, small, gray, origin) -> int:
        """지난 동작이 같은 자리에서 이어지고 화면이 그대로면 센 횟수, 아니면 0. 모델은 부르지 않는다."""
        prev, act = self._lg_prev, self._lg_act
        failed = any(not r.get("ok", True) for r in (history[-1].results or [])) if history else False
        if prev is None or failed:
            self.guard.reset()
            return 0
        url1 = (browser or {}).get("url", "") or self.last_url
        return self.guard.observe(act, self.last_url, url1, prev[2], len((browser or {}).get("tabs") or []),
                                  prev[0], gray, prev[1], small, origin)

    def _drop_old_images(self):
        for m in self.msgs:
            if m["role"] in ("user", "tool") and isinstance(m["content"], list):
                text = "".join(p.get("text", "") for p in m["content"] if "img" not in p)
                m["content"] = [{"text": text.replace("\nscreenshot:\n\n</observation>", "\n</observation>")}]

    def _append_observation(self, feedback, browser, size, png):
        self._drop_old_images()
        head = feedback + "\n" + self._observation(browser, size)
        self.msgs.append({"role": "tool", "content": [{"text": head}, {"img": png}, {"text": "\n</observation>"}]})

    def _log_harness(self):
        if (self.loopcut or self.endcheck) and not self._harness_logged:
            logging.getLogger(__name__).warning("KORMo harness %s", json.dumps(
                {**self.harness_stats, "responses": self.harness_responses}, sort_keys=True))
            self._harness_logged = True

    def _stop(self, answer, ok=False):
        if self.read and self._reader.active:
            self._reader.reason = "Reading stopped because no usable screenshot was available."
            self._reader.finish()
            self._read_logged = False
        self._log_harness()
        self._log_read()
        return [{"op": "stop", "ok": ok, "answer": answer}], ["끝"], "", {"input": 0, "cached": 0, "output": 0}, 0, ""

    def plan(self, text, frame_path, w, h, history, ctx=None):
        if self._cancelled.is_set():
            raise RuntimeError("cancelled")
        browser = self._browser(ctx)
        frame = frame_path if not isinstance(frame_path, (list, tuple)) else list(frame_path)[-1]
        new_task = not history or not self.msgs
        meta = ctx if isinstance(ctx, dict) else {}
        current = _scroll_view(meta, browser, w, h)
        same_view = current == self.scroll_view
        if new_task and self.read:
            from .kormo_read import Reader
            self._reader = Reader(text)
            self.read_stats, self.read_log = self._reader.stats, self._reader.log
            self._read_logged = False
        if new_task:
            self.repeat_guard = RepeatGuard()
            self._check_answer, self._request = None, text
            self.harness_stats = dict.fromkeys(self.harness_stats, 0)
            self.harness_responses = {"loopcut": {}, "endcheck": {}}
            self._harness_logged = self._after_loopcut = False
        self.confirmed_scroll = None
        if new_task or current != self.scroll_view:
            self._scroll_hover = self._scroll_before = None
        self.scroll_view = current
        reading = self.read and not new_task and self._reader.active
        if not self.desk and not self._usable(browser) and not reading:
            self.drop_prepared()
            if browser and browser.get("front", True):
                # 브라우저는 앞에 있는데 웹 내용 자리가 비었다: 페이지가 뜨는 중이거나 앱이 늦게 읽은 것이다.
                # 끝내지 않고 조금 기다렸다 다시 본다(2026-12-28 학교 PC: 유튜브로 옮긴 직후 rect 가 비어 끝나 버렸다).
                if self._waits < len(PAGE_WAITS):
                    if self._waits == 0:
                        self._held = history[-1] if history else None   # 앞 동작의 결과는 다음 판단 때 모델에 알린다
                    time.sleep(PAGE_WAITS[self._waits]); self._waits += 1
                    return [{"op": "inspect"}], ["페이지가 뜨기를 기다림"], "wait page", {"input": 0, "cached": 0, "output": 0}, 0, ""
                return self._stop(BROWSER_UNREAD)
            return self._stop(ONLY_BROWSER)
        held, self._held, self._waits = self._held, None, 0
        shot = self._shot(frame, browser)
        if shot is None and reading:
            image = _frame_image(frame)
            if image is not None:
                shot = png_b64(image), image.size, (0, 0), _small(image), image.convert("L"), browser
        if shot is None:
            self.drop_prepared()
            return self._stop("화면을 읽지 못했습니다" if self.desk else ONLY_BROWSER)
        png, size, origin, small, gray, browser = shot
        view = self._view(browser, gray)
        # 미리 읽은 그림과 지금 그림이 비슷해도 창 위치는 다를 수 있다. 굴리기와 비교는 실제 실행 직전 프레임 기준.
        scroll_ctx = {"size": gray.size, "origin": origin, "browser": browser,
                      "front_rect": meta.get("front_rect")}
        t0 = time.monotonic()
        call, used = None, ""
        read_feedback = None
        if self.read and not new_task:
            reader = self._reader
            failed = any(not r.get("ok", True) for r in (history[-1].results or []))
            if self._scroll_hover is not None:
                scroll_ctx.update(last_action="hover", pointer=self._scroll_hover)
            if reader.active:
                _, actual_rect = _scroll_target(scroll_ctx)
                failed = failed or tuple(actual_rect) != reader.rect
                rect = reader.rect
            else:
                _, rect = _scroll_target(scroll_ctx)
            sample = _scroll_sample(rect, origin, gray)
            moved = None
            if self._scroll_before is not None and same_view:
                old_rect, before, _ = self._scroll_before
                if tuple(rect) == tuple(old_rect):
                    moved = _scroll_moved(before, sample)
                    if reader.awaiting is not None:
                        item0, rect0, view0, _ = reader.awaiting
                        reader.awaiting = item0, rect0, view0, before
            reader.observe(sample, current, moved, failed)
            if reader.active:
                self.drop_prepared()
                self._observe_scroll(history[-1], origin, gray)
                item, read_feedback = reader.advance(sample, current, failed, self._read_ask, moved)
                if reader.restore:
                    self.pending = []
                    self._scroll_before = self._scroll_hover = None
                    self.guard.reset()
                    self.repeat_guard = RepeatGuard()
                    self._lg_act = self._lg_prev = None
                    self._log_harness()
                    self._log_read()
                    items, labels, note, _, _, extra = reader.saved
                    return items, labels, note, {"input": 0, "cached": 0, "output": 0}, int((time.monotonic()-t0)*1000), extra
                self.guard.reset()
                self.repeat_guard = RepeatGuard()
                self._lg_act = self._lg_prev = None
                if item is not None:
                    item = clean_item(item, w, h)
                    reader.last_px = item["px"]
                    self._scroll_hover = reader.point
                    self._scroll_before = rect, sample.copy(), item
                    return [item], [f"읽는 중 {reader.pages+1}쪽"], "read", {"input": 0, "cached": 0, "output": 0}, int((time.monotonic()-t0)*1000), ""
                self._scroll_before = None
                self._read_logged = False
        if new_task:
            self.pending, self.pointer, self.last_url = [], None, ""
            self.guard.reset(); self._lg_act = self._lg_prev = None
            with self._lock:
                sc, pre = self._st["spec"], self._st["pre"]
                self._st["spec"], self._st["pre"] = None, None
            if sc is not None:
                if sc["text"] == _norm(text) and self._same_frame(sc, frame, small, view):
                    call, used = sc["call"], "hit"
                    self.msgs = [{"role": "system", "content": self.system}, sc["first"]]
                    size, origin = sc["size"], sc["origin"]
                    self.stats["hit"] += 1
                else:
                    sc["call"].cancel()
                    self.stats["miss_text" if sc["text"] != _norm(text) else "miss_frame"] += 1
            if call is None:
                if pre is not None and self._same_frame(pre, frame, small, view):
                    png, size, origin = pre["png"], pre["size"], pre["origin"]   # 같은 화면: 미리 읽은 그림 그대로(앞부분 재사용)
                    used = "prefetch"
                    self.stats["pre_hit"] += 1
                elif pre is not None:
                    pre["call"].cancel()
                self.msgs = [{"role": "system", "content": self.system}, self._first_user(text, png, browser, size)]
        else:
            self.drop_prepared()
            n_loop = self._loop_count(history, browser, small, gray, origin)
            if n_loop >= LOOP_STOP_AT:
                self.pending = []
                return self._stop(LOOP_STOPPED)
            prev = [held] if held is not None else history
            still = self._observe_scroll(prev[-1], origin, gray)
            if self._scroll_hover is not None:
                scroll_ctx.update(last_action="hover", pointer=self._scroll_hover)
            n_repeat = self.repeat_guard.observe(
                self.pending, self.pointer, self._lg_prev, gray, small, origin, same_view,
                any(not r.get("ok", True) for r in (prev[-1].results or [])),
                desktop=browser is None, os_name=self.os_name) if self.loopcut else 0
            fb = read_feedback if read_feedback is not None else self._feedback(prev, browser, still)
            if self._check_answer is not None:
                self.harness_stats["endcheck_asked"] += 1
                fb = ENDCHECK_NOTICE + "\n<user_request>\n" + self._request + "\n</user_request>"
            elif self.loopcut and n_repeat >= 3:
                fb += " " + LOOPCUT_NOTICE
                self.harness_stats["loopcut_notices"] += 1
                self._after_loopcut = True
            if not self.loopcut and n_loop == LOOP_NOTE_AT:    # 그 걸음의 관찰 글에만(보통 걸음의 프롬프트는 그대로)
                fb += " " + LOOP_NOTICE
            self._append_observation(fb, browser, size, png)
        self.last_url = (browser.get("url", "") or self.last_url) if browser is not None else ""
        self._scroll_before = None
        self._lg_act = None
        self._lg_prev = (gray, small, len((browser or {}).get("tabs") or []))
        cx = {"size": gray.size if browser is None else size, "origin": origin, "os": self.os_name,
              "pointer": self.pointer, "browser": browser}
        items, labels, note, tokens = [], [], "", {"input": 0, "cached": 0, "output": 0}
        attempt = 0
        while attempt < 3:
            attempt += 1
            call = self._query() if call is None else self._wait_call(call)
            if self._cancelled.is_set():
                raise RuntimeError("cancelled")
            if call.err is not None and used == "hit":     # 미리 한 판단이 끊겼거나 실패: 같은 대화로 새로 묻는다
                call = self._query()
            if call.err is not None:
                raise RuntimeError(f"KORMo 서버 오류: {call.err}")
            tm = call.timings or {}
            tokens["input"] += int(tm.get("prompt_n") or 0) + int(tm.get("cache_n") or 0)
            tokens["cached"] += int(tm.get("cache_n") or 0)
            tokens["output"] += int(tm.get("predicted_n") or 0)
            text_out = call.text
            self.msgs.append({"role": "assistant", "content": text_out})
            self.calls.append({"used": used, "prompt_n": tm.get("prompt_n"), "predicted_n": tm.get("predicted_n"),
                               "wall_s": round(call.t_end - t0, 3)})
            used, call = "", None
            try:
                name, a = parse_call(text_out, self.spec)
            except ValueError as e:
                fail = f"Failed: invalid tool call ({e})."
            else:
                if self._after_loopcut:
                    counts = self.harness_responses["loopcut"]
                    counts[name] = counts.get(name, 0) + 1
                    self._after_loopcut = False
                if self._check_answer is not None:
                    counts = self.harness_responses["endcheck"]
                    counts[name] = counts.get(name, 0) + 1
                    if name == "finished":
                        a = {**a, "answer": a.get("answer") or self._check_answer}
                    elif name not in TERMINAL:
                        self.harness_stats["endcheck_continued"] += 1
                    self._check_answer = None
                    checked = True
                else:
                    checked = False
                read_replaced = False
                if self.read and name == "finished" and a.get("ok", True) and self._reader.held_answer:
                    a = {**a, "answer": self._reader.replace_answer()}
                    read_replaced = True
                if self.read and name == "finished" and a.get("ok", True) and not read_replaced:
                    _, probe_rect = _scroll_target({**scroll_ctx, "last_action": None})
                    if (self._reader.eligible(current, probe_rect)
                            and getattr(self, "deadline", float("inf"))-time.monotonic() >= 25):
                        stopped, _ = tool_to_items(name, a, cx)
                        if stopped and stopped[0].get("ok"):
                            saved = (stopped, [f"finished: {str(a.get('answer') or name)[:60]}"], name,
                                     tokens.copy(), int((time.monotonic()-t0)*1000), "")
                            sample = _scroll_sample(probe_rect, origin, gray)
                            if sample is not None:
                                item = clean_item(self._reader.probe(probe_rect, current, sample, saved), w, h)
                                self._reader.last_px = item["px"]
                                self.pending = [(name, a, 1)]
                                self._scroll_before = probe_rect, sample.copy(), item
                                self._scroll_hover = self._reader.point
                                self.guard.reset()
                                self.repeat_guard = RepeatGuard()
                                self._lg_act = None
                                items, labels, note = [item], ["읽는 중 1쪽"], "read"
                                break
                if (name == "finished" and self.endcheck and not checked and not read_replaced
                        and self.harness_stats["endcheck_asked"] < 2):
                    self._check_answer = str(a.get("answer", "") or "")
                    self.pending = []
                    items, labels, note = [{"op": "inspect"}], ["완료 확인용 화면 관찰"], "endcheck"
                    break
                got, why = tool_to_items(name, a, scroll_ctx if name == "scroll" else cx)
                if self.read and name == "scroll" and got:
                    _, read_rect = _scroll_target(scroll_ctx)
                    recheck = self._reader.recheck_scroll(
                        current, read_rect, got[0], getattr(self, "deadline", float("inf"))-time.monotonic())
                    if recheck:
                        self._scroll_before = None
                        self.guard.reset()
                        self.repeat_guard = RepeatGuard()
                        self._lg_act = None
                        if recheck == "retry":
                            self._append_observation(
                                "Not executed: this list or document was already read from top to bottom. Use the matching lines above and call finished.",
                                browser, size, png)
                            self.pending = []
                            attempt -= 1
                            continue
                        name, a = "finished", {"answer": self._reader.replace_answer()}
                        got, why = tool_to_items(name, a, cx)
                if got and name in ("click", "double_click"):   # 앱이 누르기 직전에 그 자리 이름과 견준다(다르면 안 누름)
                    en = namecheck.target_name(text_out)
                    if en:
                        got[0]["expect_name"] = en
                if got is not None:
                    got = [clean_item(it, w, h) if it["op"] != "inspect" else it for it in got]
                    if all(got):
                        if name in ("click", "double_click", "right_click", "hover", "focus") and got[0].get("x") is not None:
                            self.pointer = (got[0]["x"], got[0]["y"])
                        self.pending = [(name, a, len(got))] if name not in TERMINAL else []
                        if name == "scroll":
                            _, rect = _scroll_target(scroll_ctx)
                            self._scroll_before = rect, _scroll_sample(rect, scroll_ctx["origin"], gray), got[0]
                        else:
                            self._scroll_hover = self.pointer if name == "hover" else None
                        if name in LOOP_KINDS:
                            pos = (got[0]["x"], got[0]["y"]) if name != "type" else self.pointer
                            self._lg_act = (name, pos) if pos is not None else None
                        if self.read:
                            _, read_rect = _scroll_target(scroll_ctx)
                            self._reader.action(name, got[0], read_rect, current,
                                                _scroll_sample(read_rect, origin, gray))
                        lab = a.get("text") or a.get("url") or a.get("answer") or name
                        items, labels, note = got, [f"{name}: {str(lab)[:60]}"] * len(got), name
                        if name in TERMINAL:
                            self._log_harness()
                            self._log_read()
                        break
                    why = "action out of range"
                fail = "No action executed." if why == "unknown" else f"Failed: `{name}` execution failed: {why}."
            # 바꿀 수 없는 도구: 같은 화면으로 실패 글을 돌려주고 한 번 더 묻는다
            self._append_observation(fail, browser, size, png)
        ms = int((time.monotonic() - t0) * 1000)
        if not items:
            self.pending = []
            self._scroll_hover = None
        return items, labels, note, tokens, ms, ""

    def close(self):
        if self.read and self._reader.active:
            self._reader.reason = "Reading was cancelled."
            self._reader.finish()
            self._read_logged = False
        if self.loopcut or self.endcheck or self.read:
            self._cancelled.set()
            if self._active_call is not None:
                self._active_call.cancel()
        self.drop_prepared()
        self._log_harness()
        self._log_read()


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())
