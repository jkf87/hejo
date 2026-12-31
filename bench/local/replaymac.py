"""저장된 실제 그림을 상태에 따라 돌려주는 가짜 맥(화면 조작 없음). 실제 화면 성공이 아니다.

calc: 「계산기를 열어서 123 곱하기 45…」 실행(9a44)의 그림. 계산기 표시는 상태 기계로 셈한다.
      0 = 00089, 123× = 00092, 5,535(123×45) = 00095 는 실제 그림. 그 밖의 표시는 00089 의 표시 칸에 글을 그려 만든다.
write: 「텍스트 편집기에서 새 문서…」 실행(c833)의 그림. 바탕 00067 → 열기 창 00076 → 빈 새 문서(00080 의 글 칸을 지워 만듦)
      → 친 글(00080 의 글 칸에 모델이 친 글을 그려 만듦).
"""
from __future__ import annotations

import asyncio
import base64
import io
import pathlib
import re
import sys
import time

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from grade import KEYMAP, calc_button, nk  # noqa: E402

from hejo.protocol import decode, encode  # noqa: E402

RUNS = pathlib.Path.home() / "hejo/runs"
FR = {
    "calc0": RUNS / "20261227-110514-9a44/frames/00089.jpg",
    "calc123x": RUNS / "20261227-110514-9a44/frames/00092.jpg",
    "calc5535": RUNS / "20261227-110514-9a44/frames/00095.jpg",
    "desk": RUNS / "20261227-110421-c833/frames/00067.jpg",
    "dialog": RUNS / "20261227-110421-c833/frames/00076.jpg",
    "doc": RUNS / "20261227-110421-c833/frames/00080.jpg",
}
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"


def _font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default()


def _fmt(v: float) -> str:
    if v == int(v):
        return f"{int(v):,}"
    return f"{v:,.6g}"


class Calc:
    def __init__(self):
        self.display, self.acc, self.op, self.new = "0", None, None, False
        self.expr = ""          # 위 작은 줄(=을 누른 뒤 보이는 식)
        self.typed = ""         # 큰 줄에 보이는 입력(예: 123×4)

    def press(self, k):
        if k is None:
            return
        if k.isdigit():
            if self.new or self.display == "0":
                self.display, self.new = k, False
            else:
                self.display += k
            self.typed = (self.typed + k) if self.op else self.display
            self.expr = ""
        elif k in "+−×÷":
            self.acc, self.op, self.new = float(self.display.replace(",", "")), k, True
            self.typed = self.display + k
            self.expr = ""
        elif k == "=" and self.op is not None and self.acc is not None:
            b = float(self.display.replace(",", ""))
            r = {"+": self.acc + b, "−": self.acc - b, "×": self.acc * b, "÷": self.acc / b if b else 0}[self.op]
            self.expr = f"{_fmt(self.acc)}{self.op}{_fmt(b)}".replace(",", "")
            self.display, self.acc, self.op, self.new, self.typed = _fmt(r), None, None, True, ""
        elif k == "AC":
            self.__init__()

    def big(self) -> str:
        return self.typed or self.display

    def image(self) -> Image.Image:
        if self.big() == "0" and not self.expr:
            return Image.open(FR["calc0"]).convert("RGB")
        if self.big() == "123×" and not self.expr:
            return Image.open(FR["calc123x"]).convert("RGB")
        if self.expr == "123×45" and self.display == "5,535":
            return Image.open(FR["calc5535"]).convert("RGB")
        im = Image.open(FR["calc0"]).convert("RGB")
        d = ImageDraw.Draw(im)
        bg = im.getpixel((440, 375))
        d.rectangle((386, 356, 506, 398), fill=bg)
        f = _font(19)
        w = d.textlength(self.big(), font=f)
        d.text((503 - w, 375), self.big(), fill=(235, 235, 235), font=f)
        if self.expr:
            f2 = _font(12)
            w2 = d.textlength(self.expr, font=f2)
            d.text((503 - w2, 360), self.expr, fill=(150, 150, 150), font=f2)
        return im


class Writer:
    def __init__(self):
        self.state, self.spot, self.query, self.text = "desk", False, "", ""

    def image(self) -> Image.Image:
        if self.state in ("desk", "dialog"):
            return Image.open(FR[self.state]).convert("RGB")
        im = Image.open(FR["doc"]).convert("RGB")
        d = ImageDraw.Draw(im)
        d.rectangle((118, 96, 438, 300), fill=(255, 255, 255))
        f = _font(8)
        for i, line in enumerate(self.text.split("\n")[:24]):
            d.text((120, 97 + i * 8), line[:80], fill=(20, 20, 20), font=f)
        return im

    def lines(self) -> list[str]:
        return [l for l in self.text.split("\n") if l.strip()]

    def act(self, it):
        op = it["op"]
        if op == "open_app" and re.search(r"(?i)textedit|텍스트", it["name"]):
            if self.state == "desk":
                self.state = "dialog"
        elif op == "hotkey":
            ks = sorted(nk(k) for k in it["keys"])
            if ks == ["cmd", "space"]:
                self.spot, self.query = True, ""
            elif ks == ["cmd", "n"] and self.state == "dialog":
                self.state = "doc"
            elif ks == ["cmd", "a"] and self.state == "doc":
                self.sel_all = True
        elif op == "text":
            if self.spot:
                self.query += it["text"]
            elif self.state == "doc":
                if getattr(self, "sel_all", False):
                    self.text, self.sel_all = "", False
                self.text += it["text"]
        elif op == "press":
            k = nk(it["key"])
            if self.spot and k == "enter":
                if re.search(r"(?i)textedit|텍스트", self.query) and self.state == "desk":
                    self.state = "dialog"
                self.spot = False
            elif self.spot and k == "escape":
                self.spot = False
            elif self.state == "doc" and k == "enter":
                self.text += "\n"
            elif self.state == "dialog" and k == "escape":
                pass
        elif op == "click" and self.state == "dialog":
            if 393 <= it["x"] <= 445 and 320 <= it["y"] <= 337:
                self.state = "doc"


class ReplayMac:
    def __init__(self, path, scene: str):
        self.path, self.scene = path, scene
        self.calc, self.writer = Calc(), Writer()
        self.seq, self.executed, self.finishes = 0, [], []

    def frame(self):
        im = (self.calc if self.scene == "calc" else self.writer).image()
        b = io.BytesIO()
        im.save(b, "JPEG", quality=85)
        self.seq += 1
        return {"type": "frame", "seq": self.seq, "t": time.time(), "w": im.width, "h": im.height,
                "jpeg_b64": base64.b64encode(b.getvalue()).decode()}

    def do(self, it):
        if self.scene == "calc":
            op = it["op"]
            if op == "click":
                self.calc.press(calc_button(it["x"], it["y"]))
            elif op == "press":
                self.calc.press(KEYMAP.get(nk(it["key"])))
            elif op == "text":
                for ch in it["text"]:
                    self.calc.press(KEYMAP.get(ch.lower()))
        else:
            self.writer.act(it)

    async def connect(self):
        self.r, self.w = await asyncio.open_unix_connection(str(self.path), limit=64 * 1024 * 1024)
        await self.send({"type": "hello", "role": "mac", "v": 1})
        await self.send({"type": "screen", "w": 1920, "h": 1080, "scale": 2})
        await self.send({"type": "lock", "locked": False})
        self.task = asyncio.create_task(self._loop())

    async def send(self, m):
        self.w.write(encode(m))
        await self.w.drain()

    async def _loop(self):
        while True:
            line = await self.r.readline()
            if not line:
                return
            m = decode(line)
            if not m:
                continue
            if m["type"] == "capture":
                await self.send(self.frame())
            elif m["type"] == "actions":
                for it in m["items"]:
                    t0 = time.time()
                    self.do(it)
                    self.executed.append(it)
                    await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], "ok": True,
                                     "t_start": t0, "t_end": time.time(), "error": None})
            elif m["type"] == "confirm":
                await self.send({"type": "confirm_reply", "id": m["id"], "allow": False})
            elif m["type"] == "finish":
                self.finishes.append(m)

    async def close(self):
        self.task.cancel()
        self.w.close()
