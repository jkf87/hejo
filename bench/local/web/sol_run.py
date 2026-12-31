"""sol 시험장: 우리 브레인을 임시 소켓에 그대로 띄우고, 화면 없는 크로미움을 「맥 앱」처럼 붙인다(ReplayMac 자리).

uv run --project ../../../brain --with playwright==1.64.0 python sol_run.py --tasks T1 --reps 1 --tag first
브레인·지시문·출력 틀은 고치지 않는다(brain/src 를 그대로 import).

BrowserMac: 프레임 = 위 40px 가짜 브라우저 막대(탭·주소) + 1280×720 페이지 → 긴 변 1056 으로 줄임(맥 앱 프레임과 같은 크기).
- 막대 클릭·cmd+L: 주소 칸 모드(그다음 text 는 주소에, Enter 로 이동, 주소가 아니면 DuckDuckGo 검색)
- cmd+T 새 탭(+주소 칸), cmd+W 탭 닫기, cmd+[ 뒤로, cmd+] 앞으로, cmd+R 새로 고침, cmd+숫자 탭 고르기
- open_app: 브라우저 이름이면 이미 앞에 있다고 ok, 다른 앱은 app not found
- confirm 은 모두 거절(ReplayMac 과 같다). front_title 은 메신저 아님.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import time
import urllib.parse

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import webcommon as wc  # noqa: E402

from hejo.protocol import decode, encode, sock_path  # noqa: E402

BAR = 40
FW, FH = 1056, round((wc.H + BAR) * 1056 / wc.W)   # 1056 × 627
SC = wc.W / FW
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
BROWSERS = re.compile(r"(?i)safari|chrome|chromium|firefox|edge|whale|arc|brave|브라우저|사파리|크롬|웨일|엣지")
MODS = {"cmd": "Meta", "command": "Meta", "ctrl": "Control", "control": "Control", "alt": "Alt", "option": "Alt",
        "opt": "Alt", "shift": "Shift"}
KEYS = {"enter": "Enter", "return": "Enter", "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": " ",
        "backspace": "Backspace", "delete": "Backspace", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft",
        "right": "ArrowRight", "pageup": "PageUp", "pagedown": "PageDown", "home": "Home", "end": "End"}


def _font(n):
    try:
        return ImageFont.truetype(FONT, n)
    except OSError:
        return ImageFont.load_default()


def nk(k: str) -> str:
    return str(k).strip().lower()


class BrowserMac:
    def __init__(self, b: wc.Browser, shots: pathlib.Path):
        self.b, self.shots = b, shots
        self.seq, self.executed, self.finishes = 0, [], []
        self.addr = None          # 주소 칸 모드일 때 입력 글
        self.plan_s = []          # 프레임을 보낸 뒤 actions 가 올 때까지(판단 한 번)
        self.t_frame = None

    # ---- 화면
    async def frame(self):
        png = await self.b.shot()
        page = Image.open(io.BytesIO(png)).convert("RGB")
        im = Image.new("RGB", (wc.W, wc.H + BAR), (222, 222, 226))
        im.paste(page, (0, BAR))
        d = ImageDraw.Draw(im)
        x = 8
        for p in self.b.ctx.pages[:6]:
            try:
                title = (await p.title())[:18] or "새 탭"
            except Exception:
                title = "탭"
            act = p is self.b.page
            d.rounded_rectangle((x, 4, x + 170, 18), 4, fill=(255, 255, 255) if act else (205, 205, 210))
            d.text((x + 6, 5), title, fill=(30, 30, 30), font=_font(10))
            x += 176
        d.rounded_rectangle((90, 21, 1190, 37), 6, fill=(255, 255, 255),
                            outline=(30, 110, 230) if self.addr is not None else (190, 190, 195))
        shown = self.addr if self.addr is not None else wc.dec(self.b.page.url)
        d.text((100, 22), shown[:150], fill=(20, 20, 20), font=_font(12))
        d.text((10, 22), "←  →  ⟳", fill=(80, 80, 80), font=_font(12))
        im = im.resize((FW, FH), Image.LANCZOS)
        self.last = im
        bb = io.BytesIO()
        im.save(bb, "JPEG", quality=85)
        self.seq += 1
        n = self.seq
        im.save(self.shots / f"f{n:03d}.jpg", "JPEG", quality=70)
        self.t_frame = time.time()
        return {"type": "frame", "seq": n, "t": time.time(), "w": FW, "h": FH,
                "jpeg_b64": base64.b64encode(bb.getvalue()).decode()}

    def pt(self, x, y):
        return float(x) * SC, float(y) * SC - BAR    # 페이지 좌표(막대 위면 음수)

    # ---- 동작
    async def go_addr(self):
        q = (self.addr or "").strip()
        self.addr = None
        if not q:
            return
        if re.match(r"(?i)^https?://", q) or (re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", q, re.I) and " " not in q):
            url = q if q.lower().startswith("http") else "https://" + q
        else:
            url = "https://duckduckgo.com/?q=" + urllib.parse.quote(q)
        await self.b.page.goto(url, timeout=60000, wait_until="domcontentloaded")

    async def do(self, it):
        op = it["op"]
        b = self.b
        page = b.page
        before = len(b.ctx.pages)
        if op == "open_app":
            if not BROWSERS.search(str(it.get("name", ""))):
                return "app not found"
        elif op == "hotkey":
            ks = [nk(k) for k in it.get("keys", [])]
            mods = {k for k in ks if k in MODS}
            rest = [k for k in ks if k not in MODS]
            r = rest[0] if rest else ""
            if mods == {"cmd"} and r == "l":
                self.addr = ""
            elif mods == {"cmd"} and r == "t":
                b.page = await b.ctx.new_page(); self.addr = ""
            elif mods == {"cmd"} and r == "w":
                if len(b.ctx.pages) > 1:
                    await page.close(); b.page = b.ctx.pages[-1]
            elif mods == {"cmd"} and r in ("[", "left"):
                await page.go_back()
            elif mods == {"cmd"} and r in ("]", "right"):
                await page.go_forward()
            elif mods == {"cmd"} and r == "r":
                await page.reload()
            elif mods == {"cmd"} and r.isdigit() and r != "0":
                i = min(int(r), len(b.ctx.pages)) - 1
                b.page = b.ctx.pages[i]; await b.page.bring_to_front()
            elif self.addr is not None and mods == {"cmd"} and r == "a":
                pass                      # 주소 칸 전체 선택: 다음 글이 바꾼다
            else:
                combo = "+".join([MODS[m] for m in ks if m in MODS] + [KEYS.get(k, k.upper() if len(k) == 1 else k) for k in rest])
                await page.keyboard.press(combo)
        elif op == "text":
            if self.addr is not None:
                self.addr += it.get("text", "")
            else:
                await page.keyboard.type(it.get("text", ""), delay=20)
        elif op == "press":
            k = nk(it.get("key", ""))
            if self.addr is not None:
                if k in ("enter", "return"):
                    await self.go_addr()
                elif k in ("escape", "esc"):
                    self.addr = None
                elif k in ("backspace", "delete"):
                    self.addr = self.addr[:-1]
            else:
                await page.keyboard.press(KEYS.get(k, k))
        elif op in ("click", "move"):
            x, y = self.pt(it["x"], it["y"])
            if y < 0:
                if op == "click":
                    if y >= 21 - BAR:     # 주소 칸
                        self.addr = ""
                    elif y < 18 - BAR:    # 탭 띠
                        i = int(x // 176)
                        if i < len(b.ctx.pages):
                            b.page = b.ctx.pages[i]
                return None
            self.addr = None
            if op == "move":
                await page.mouse.move(x, y)
            else:
                await page.mouse.click(x, y, button="right" if it.get("button") == "right" else "left",
                                       click_count=int(it.get("count") or 1))
        elif op == "scroll":
            x, y = self.pt(it.get("x", FW / 2), it.get("y", FH / 2))
            await page.mouse.move(x, max(y, 1))
            px = float(it.get("px", 300)) * SC
            await page.mouse.wheel(0, px if it.get("dir") == "down" else -px)
        elif op == "drag":
            x, y = self.pt(it["x"], it["y"]); x2, y2 = self.pt(it["x2"], it["y2"])
            await page.mouse.move(x, y); await page.mouse.down()
            for p in (it.get("path") or [[it["x2"], it["y2"]]]):
                await page.mouse.move(*self.pt(*p), steps=4)
            await page.mouse.up()
        elif op in ("ink", "inspect", "stop"):
            pass
        else:
            return f"unsupported op {op}"
        await page.wait_for_timeout(500)
        if b.follow_new(before):
            await b.page.bring_to_front()
        await b.settle(400)
        return None

    # ---- 연결(ReplayMac 과 같다)
    async def connect(self):
        self.r, self.w = await asyncio.open_unix_connection(str(sock_path()), limit=64 * 1024 * 1024)
        await self.send({"type": "hello", "role": "mac", "v": 1, "caps": ["front_title", "send_guard", "path"]})
        await self.send({"type": "screen", "w": FW, "h": FH, "scale": 1, "menubar": 0})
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
            t = m["type"]
            if t == "capture":
                await self.send(await self.frame())
            elif t == "actions":
                if self.t_frame:
                    self.plan_s.append(round(time.time() - self.t_frame, 2))
                    self.t_frame = None
                failed = None
                for it in m["items"]:
                    t0 = time.time()
                    if failed:
                        res = {"ok": False, "error": "skipped"}
                    else:
                        try:
                            e = await self.do(it)
                        except Exception as ex:  # noqa: BLE001
                            e = f"{ex.__class__.__name__}: {str(ex)[:200]}"
                        res = {"ok": e is None, "error": e}
                        failed = e
                    self.executed.append({**{k: v for k, v in it.items() if k != "id"}, "error": res["error"]})
                    await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], **res,
                                     "t_start": t0, "t_end": time.time()})
            elif t == "confirm":
                await self.send({"type": "confirm_reply", "id": m["id"], "allow": False})
            elif t == "front_title":
                await self.send({"type": "front_title", "id": m["id"], "messenger": False, "title": None})
            elif t == "ping":
                await self.send({"type": "pong", "id": m["id"], "busy": False, "confirm": False})
            elif t == "finish":
                self.finishes.append(m)

    async def close(self):
        self.task.cancel()
        self.w.close()


async def one(tid, rep, tag, out):
    from hejo.planner import CodexPlanner
    from hejo.server import Brain, Limits

    start, task = wc.TASKS[tid]
    d = wc.RES / f"sol_{tag}" / f"{tid}_r{rep}"
    d.mkdir(parents=True, exist_ok=True)
    b = wc.Browser()
    await b.start(start)
    planner = CodexPlanner()
    brain = Brain(lambda: planner, Limits(max_calls=wc.MAX_STEPS, max_seconds=wc.MAX_SECONDS), None)
    await brain.start()
    mac = BrowserMac(b, d)
    await mac.connect()
    await asyncio.sleep(0.2)
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "control", "v": 1}))
    w.write(encode({"type": "task", "text": task}))
    await w.drain()
    t0 = time.monotonic()
    fin = None
    while time.monotonic() - t0 < wc.MAX_SECONDS + 60:
        try:
            line = await asyncio.wait_for(r.readline(), 1.0)
        except asyncio.TimeoutError:
            continue
        m = decode(line)
        if m and m["type"] == "finish":
            fin = m
            break
    secs = time.monotonic() - t0
    w.close()
    await b.remember()
    final_url, final_text = b.page.url, await b.text()
    try:
        (d / "final.png").write_bytes(await b.shot())
    except Exception:
        pass
    (d / "final.txt").write_text(final_text)
    await mac.close()
    await brain.close()
    planner.close()
    visited = dict(b.visited)
    await b.close()
    summ, plan_s = {}, []
    for s in sorted(pathlib.Path(os.environ["HEJO_RUNS"]).glob("*/summary.json")):
        summ = json.loads(s.read_text())
    for ev in sorted(pathlib.Path(os.environ["HEJO_RUNS"]).glob("*/events.jsonl")):
        for line in open(ev):
            e = json.loads(line)
            if e.get("type") == "plan" and e.get("frame_t") and e.get("t_log"):
                plan_s.append(round(e["t_log"] - e["frame_t"], 2))   # 판단 한 번: 본 프레임 → 계획 기록
    finished = bool(fin and fin.get("ok"))
    answer = (fin or {}).get("answer") or ""
    j = wc.judge(tid, final_url, final_text, answer, finished, visited)
    rec = {"model": "sol", "tag": tag, "task": tid, "rep": rep, "success": j["success"],
           "false_finish": j["false_finish"], "terminal": "finish_ok" if finished else ("finish_fail" if fin else None),
           "answer": answer, "error": (fin or {}).get("error") if fin else "no finish", "judge": j,
           "final_url": wc.dec(final_url), "secs": round(secs, 1), "steps": summ.get("model_calls"),
           "tokens": summ.get("tokens"), "plan_s": plan_s, "actions": mac.executed}
    (d / "actions.json").write_text(json.dumps(mac.executed, ensure_ascii=False, indent=1))
    wc.append(out, rec)
    print(json.dumps({k: rec[k] for k in ("task", "rep", "success", "false_finish", "terminal", "answer", "error",
                                           "secs", "steps")}, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="T1,T2,T3,T4,T5")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    out = wc.RES / f"sol_{a.tag}.jsonl"
    for rep in range(1, a.reps + 1):
        for tid in a.tasks.split(","):
            td = pathlib.Path(tempfile.mkdtemp(prefix="osdweb", dir="/tmp"))
            os.environ["HEJO_SOCK"] = str(td / "a.sock")
            os.environ["HEJO_RUNS"] = str(td / "runs")
            asyncio.run(one(tid, rep, a.tag, out))


if __name__ == "__main__":
    main()
