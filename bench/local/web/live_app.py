"""FIX_kormolive_1: 가짜 앱. 헤드리스 크롬 페이지를 큰 프레임(위 80px 주소 띠) 안에 넣어 진짜 브레인(hejo serve)에 보낸다.

브레인은 시험용 소켓·runs 폴더로 따로 띄운다(켜져 있는 브레인·앱을 건드리지 않는다). 받아쓰기는 글 파일을 읽는 가짜(fakevoice_txt).
앱처럼 하는 것: frame(+browser), actions 결과, 주소 열기(cmd+l → 글 → Enter), 뒤로·앞으로, 탭, 이름 확인(NameCheck.swift 규칙).

uv run --project ../../../brain --with playwright==1.64.0 python live_app.py run --tasks T1,T2,T3,T4,T5 --reps 2 --tag nc
uv run ... python live_app.py talk --tasks T1,T4,T5 --tag talk          # talk_down → audio_partial → 0.8초 → audio
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "brain" / "src"))
import webcommon as wc  # noqa: E402
from hejo import namecheck  # noqa: E402
from hejo.protocol import decode, encode  # noqa: E402

BAND = 80                       # 위 주소 띠(웹 내용 밖)
FW, FH = wc.W, wc.H + BAND      # 프레임 1280 x 800
RES = wc.RES / "live_app"
POLL_S = 1.0                    # 프레임을 먼저 보내는 간격(초). 진짜 앱 frame_poll_ms 기본값에 맞춘다

# NameCheck.swift 와 같은 순서: 요소 자신(이름·설명·라벨·글자 요소의 글) → 부모 3단계(그릇에서 멈춤) → 안쪽 글(깊이 3, 24개)
NAMES_JS = r"""([x, y]) => {
  const clip = s => (s || "").replace(/\s+/g, " ").trim().slice(0, 80);
  const out = [];
  const add = s => { const c = clip(s); if (c && !out.includes(c)) out.push(c); };
  const VALUE_TAGS = new Set(["A", "BUTTON", "H1", "H2", "H3", "H4", "H5", "H6", "TD", "TH", "SUMMARY", "OPTION", "LABEL", "SELECT"]);
  const VALUE_ROLES = new Set(["link", "button", "menuitem", "heading", "cell", "tab", "radio", "checkbox", "option"]);
  const own = el => {
    add(el.getAttribute("aria-label")); add(el.getAttribute("title")); add(el.getAttribute("alt"));
    const lb = el.getAttribute("aria-labelledby");
    if (lb) lb.split(/\s+/).forEach(id => { const n = document.getElementById(id); if (n) add(n.innerText); });
    if (el.labels) for (const l of el.labels) add(l.innerText);
    const role = el.getAttribute("role") || "";
    if (VALUE_TAGS.has(el.tagName) || VALUE_ROLES.has(role)) add(el.innerText);
    else {   // 글자 요소(AXStaticText): 자기 바로 아래 글
      const t = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(" ");
      if (clip(t)) add(t);
    }
  };
  const el = document.elementFromPoint(x, y);
  if (!el) return {names: [], tag: ""};
  own(el);
  let cur = el.parentElement, level = 0;
  while (cur && level < 3) {
    if (cur === document.body || cur === document.documentElement) break;
    const st = getComputedStyle(cur);
    if (/(auto|scroll)/.test(st.overflowY) && cur.scrollHeight > cur.clientHeight + 2) break;   // AXScrollArea
    own(cur); cur = cur.parentElement; level++;
  }
  let seen = 0;
  const inner = (n, d) => {
    if (d > 3 || seen >= 24) return;
    for (const ch of n.childNodes) {
      if (seen >= 24) return;
      seen++;
      if (ch.nodeType === 3) add(ch.textContent);
      else if (ch.tagName === "IMG") add(ch.getAttribute("alt"));
      if (ch.nodeType === 1) inner(ch, d + 1);
    }
  };
  inner(el, 1);
  return {names: out, tag: el.tagName + (el.id ? "#" + el.id : "")};
}"""


class App:
    def __init__(self, sock, start_url, out_dir, namecheck_on=True):
        self.sock, self.start_url, self.out, self.nc_on = sock, start_url, out_dir, namecheck_on
        self.b = wc.Browser()
        self.addr = None          # 주소 칸에 초점이 있으면 친 글
        self.seq = 0
        self.finish = asyncio.get_event_loop().create_future()
        self.clicks: list[dict] = []
        self.actions: list[dict] = []
        self.last_block = None    # (x, y, norm(expect), t) — 다시 고른 같은 자리는 누른다(NameCheck.allowRepeat)
        self.first_actions_t = None

    async def start(self):
        await self.b.start(self.start_url)
        self.r, self.w = await asyncio.open_unix_connection(str(self.sock), limit=64 * 1024 * 1024)
        await self.send({"type": "hello", "role": "mac", "v": 1,
                         "caps": ["path", "talk_down", "audio_partial", "name_check", "browser_info", "type_open"]})
        await self.send({"type": "screen", "w": FW, "h": FH, "scale": 1})
        await self.send({"type": "mode", "mode": "local"})
        self.loop = asyncio.create_task(self._loop())
        self.poll = asyncio.create_task(self._poll())

    async def _poll(self):
        """진짜 앱처럼 일정 간격으로 프레임을 먼저 보낸다(Capture.swift timer, frame_poll_ms). 미리 읽기·미리 판단이 이 화면을 쓴다."""
        while True:
            await asyncio.sleep(POLL_S)
            try:
                await self.send(await self.frame())
            except Exception:  # noqa: BLE001
                pass

    async def send(self, m):
        self.w.write(encode(m))
        await self.w.drain()

    def browser_info(self):
        pages = self.b.ctx.pages
        return {"rect": [0, BAND, wc.W, wc.H], "url": wc.dec(self.b.page.url), "front": True,
                "tabs": [{"title": "", "url": wc.dec(p.url), "active": p is self.b.page} for p in pages]}

    async def frame(self):
        shot = None
        for _ in range(6):   # 이동 중에는 찍기가 실패한다: 잠깐 기다려 다시, 끝내 안 되면 직전 화면
            try:
                shot = await self.b.shot(); self.last_shot = shot; break
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.4)
        shot = shot or getattr(self, "last_shot", None) or b""
        img = Image.new("RGB", (FW, FH), (225, 228, 232))
        d = ImageDraw.Draw(img)
        d.rectangle([90, 20, FW - 90, BAND - 20], fill=(255, 255, 255))
        d.text((100, 32), (self.addr if self.addr is not None else wc.dec(self.b.page.url))[:150], fill=(30, 30, 30))
        if shot:
            img.paste(Image.open(io.BytesIO(shot)).convert("RGB"), (0, BAND))
        bio = io.BytesIO(); img.save(bio, "JPEG", quality=85)
        self.seq += 1
        return {"type": "frame", "seq": self.seq, "t": time.time(), "w": FW, "h": FH,
                "jpeg_b64": base64.b64encode(bio.getvalue()).decode(), "browser": self.browser_info()}

    async def _loop(self):
        while True:
            line = await self.r.readline()
            if not line:
                return
            m = decode(line)
            if not m:
                continue
            t = m["type"]
            try:
                if t == "capture":
                    await self.send(await self.frame())
                elif t == "ping":
                    await self.send({"type": "pong", "id": m["id"], "busy": False, "confirm": False})
                elif t == "front_title":
                    await self.send({"type": "front_title", "id": m["id"], "messenger": False, "title": None})
                elif t == "confirm":   # 읽기만 하는 시험: 확인이 필요한 일은 거절한다(로그인·제출 없음)
                    await self.send({"type": "confirm_reply", "id": m["id"], "allow": False})
                elif t == "actions":
                    if self.first_actions_t is None:
                        self.first_actions_t = time.monotonic()
                    await self.do_actions(m)
                elif t == "finish":
                    if not self.finish.done():
                        self.finish.set_result(m)
            except Exception as e:  # noqa: BLE001
                print("app loop error", t, repr(e)[:200], file=sys.stderr, flush=True)

    # ------------------------------------------------ 이름 확인(NameCheck.swift 와 같은 판정)
    async def name_check(self, it, px, py):
        want = it.get("expect_name")
        if not self.nc_on or it.get("button", "left") != "left" or not want or not namecheck.norm(want):
            return None, []
        try:
            got = await self.b.page.evaluate(NAMES_JS, [px, py])
        except Exception:  # noqa: BLE001
            got = {"names": [], "tag": ""}
        names = got["names"]
        v = namecheck.any_same(want, names)
        if v is True:
            return "same", names
        if v is None:
            return "unknown", names
        lb, now = self.last_block, time.monotonic()
        if lb and now - lb[3] <= 120 and lb[2] == namecheck.norm(want) and ((px - lb[0]) ** 2 + (py - lb[1]) ** 2) ** 0.5 <= 12:
            self.last_block = None
            return "repeat", names
        self.last_block = (px, py, namecheck.norm(want), now)
        return "mismatch", names

    async def do_actions(self, m):
        await self.b.remember()   # 거쳐 간 페이지(판정 T5). 마지막에만 적으면 T5 는 무엇을 해도 통과하지 못한다
        skip = False
        for it in m["items"]:
            t0 = time.time()
            if skip:
                await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], "ok": False,
                                 "t_start": t0, "t_end": t0, "error": "skipped"})
                continue
            ok, err, extra = True, None, {}
            try:
                ok, err, extra = await self.do_one(it)
            except Exception as e:  # noqa: BLE001
                ok, err = False, f"{type(e).__name__}: {str(e)[:120]}"
            self.actions.append({"op": it["op"], "ok": ok, "error": err, "t": time.monotonic()})
            await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], "ok": ok,
                             "t_start": t0, "t_end": time.time(), "error": err, **extra})
            if not ok:
                skip = True

    async def do_one(self, it):
        op, page = it["op"], self.b.page
        before = len(self.b.ctx.pages)
        if op == "click":
            x, y = it["x"], it["y"]
            if y < BAND:   # 주소 칸
                self.addr = ""
                return True, None, {}
            px, py = x, y - BAND
            verdict, names = await self.name_check(it, px, py)
            rec = {"n": len(self.clicks), "x": x, "y": y, "expect": it.get("expect_name"), "names": names[:6],
                   "verdict": verdict, "url": wc.dec(page.url)}
            if verdict == "mismatch":
                img = Image.open(io.BytesIO(await self.b.shot())).convert("RGB")
                d = ImageDraw.Draw(img)
                d.ellipse([px - 14, py - 14, px + 14, py + 14], outline=(255, 0, 0), width=4)
                rec["img"] = f"block_{len(self.clicks):02d}.png"
                img.save(self.out / rec["img"])
                self.clicks.append(rec)
                return False, namecheck.MISMATCH, {"found_name": namecheck._clip(names[0] if names else ""),
                                                   "expect_name": namecheck._clip(it.get("expect_name"))}
            self.clicks.append(rec)
            self.addr = None
            await page.mouse.click(px, py, button=it.get("button", "left"), click_count=it.get("count", 1))
            await asyncio.sleep(0.05)
            if self.b.follow_new(before):
                await self.b.page.bring_to_front()
            return True, None, {}
        if op == "move":
            await page.mouse.move(it["x"], it["y"] - BAND)
            return True, None, {}
        if op == "drag":
            await page.mouse.move(it["x"], it["y"] - BAND); await page.mouse.down()
            await page.mouse.move(it["x2"], it["y2"] - BAND, steps=10); await page.mouse.up()
            return True, None, {}
        if op == "text":
            if self.addr is not None:
                self.addr += it["text"]
            else:
                await page.keyboard.type(it["text"], delay=20)
            return True, None, {}
        if op == "press":
            k = it["key"]
            if self.addr is not None:
                if k == "enter":
                    u = self.addr.strip()
                    self.addr = None
                    if u and "://" not in u:
                        u = ("https://" + u) if "." in u and " " not in u else "https://www.google.com/search?q=" + u
                    await page.goto(u, timeout=60000)
                    return True, None, {}
                if k == "escape":
                    self.addr = None
                elif k == "backspace":
                    self.addr = self.addr[:-1]
                return True, None, {}
            keymap = {"enter": "Enter", "escape": "Escape", "tab": "Tab", "backspace": "Backspace", "delete": "Delete",
                      "space": "Space", "down": "ArrowDown", "up": "ArrowUp", "left": "ArrowLeft", "right": "ArrowRight",
                      "pagedown": "PageDown", "pageup": "PageUp", "home": "Home", "end": "End"}
            await page.keyboard.press(keymap.get(k, k))
            return True, None, {}
        if op == "hotkey":
            ks = it["keys"]
            mod = [k for k in ks if k in ("cmd", "ctrl", "alt", "shift")]
            key = [k for k in ks if k not in ("cmd", "ctrl", "alt", "shift")]
            key = key[0] if key else ""
            if "cmd" in mod and key == "l":
                self.addr = ""
            elif "cmd" in mod and key == "a" and self.addr is not None:
                self.addr = ""
            elif "cmd" in mod and key == "[":
                await page.go_back()
            elif "cmd" in mod and key == "]":
                await page.go_forward()
            elif "cmd" in mod and key == "t":
                self.b.page = await self.b.ctx.new_page(); self.addr = ""
            elif "cmd" in mod and key == "w":
                await page.close(); self.b.page = self.b.ctx.pages[-1]
            elif "cmd" in mod and key.isdigit():
                i = int(key) - 1
                if i < len(self.b.ctx.pages):
                    self.b.page = self.b.ctx.pages[i]; await self.b.page.bring_to_front()
            else:
                pm = {"cmd": "Meta", "ctrl": "Control", "alt": "Alt", "shift": "Shift"}
                await page.keyboard.press("+".join([pm[k] for k in mod] + [key]))
            return True, None, {}
        if op == "scroll":
            await page.mouse.move(it["x"], it["y"] - BAND)
            await page.mouse.wheel(0, it.get("px", 500) * (1 if it["dir"] == "down" else -1))
            return True, None, {}
        if op == "inspect":
            await asyncio.sleep(1.0)
            return True, None, {}
        return False, f"unsupported op {op}", {}

    async def close(self):
        try:
            self.loop.cancel(); self.poll.cancel()
            self.w.close()
        except Exception:  # noqa: BLE001
            pass
        await self.b.close()


def start_brain(tmp: pathlib.Path):
    env = dict(os.environ, HEJO_SOCK=str(tmp / "brain.sock"), HEJO_RUNS=str(tmp / "runs"),
               HEJO_BACKEND="openai", HEJO_MODE="local", HEJO_PLANNER="kormo", HEJO_MODEL="KORMo-Web-9B",
               HEJO_BASE_URL="http://127.0.0.1:18080/v1", OSD_VOICE_DIR=str(HERE / "fakevoice_txt"),
               HEJO_MAX_SECONDS=os.environ.get("HEJO_MAX_SECONDS", "900"),
               HEJO_MAX_CALLS=os.environ.get("HEJO_MAX_CALLS", "30"))
    log = open(tmp / "brain.log", "w")
    p = subprocess.Popen(["uv", "run", "--project", str(HERE.parents[2] / "brain"), "hejo", "serve", "--backend", "openai"],
                         env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    for _ in range(120):
        if (tmp / "brain.sock").exists():
            return p
        time.sleep(0.25)
    raise RuntimeError("brain did not start")


async def one(tid, rep, tag, opt, out):
    import webtasks2
    tasks = {**wc.TASKS, **webtasks2.TASKS}
    start, task = tasks[tid]
    d = RES / tag / f"{tid}_r{rep}"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="osdapp_", dir="/tmp"))
    brain = start_brain(tmp)
    app = App(tmp / "brain.sock", start, d, namecheck_on=not opt.no_namecheck)
    t0 = time.monotonic()
    err, fin, talk = None, None, {}
    try:
        await app.start()
        await asyncio.sleep(1.5)   # 첫 프레임이 브레인에 들어가게
        if opt.mode == "talk":
            txt = tmp / "said.txt"; txt.write_text(task, encoding="utf-8")
            await app.send({"type": "talk_down", "t": time.time()})
            await asyncio.sleep(opt.speech)
            if not opt.no_partial:
                await app.send({"type": "audio_partial", "path": str(txt), "ms": int(opt.speech * 1000), "seq": 1})
            await asyncio.sleep(opt.lead)
            t_end = time.monotonic()
            msg = {"type": "audio", "path": str(txt), "ms": int((opt.speech + opt.lead) * 1000)}
            if not opt.no_partial:
                msg.update(partial_seq=1, tail_silent=True)
            await app.send(msg)
        else:
            await app.send({"type": "type_open"})
            await asyncio.sleep(0.5)
            t_end = time.monotonic()
            await app.send({"type": "text", "text": task})
        fin = await asyncio.wait_for(app.finish, timeout=opt.timeout)
        talk = {"to_first_action_s": round(app.first_actions_t - t_end, 2) if app.first_actions_t else None}
        await app.b.remember()
        final_url, final_text = app.b.page.url, await app.b.text()
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {str(e)[:200]}"
        final_url, final_text = getattr(app.b.page, "url", ""), ""
    secs = time.monotonic() - t0
    try:
        (d / "final.png").write_bytes(await app.b.shot())
    except Exception:  # noqa: BLE001
        pass
    visited = dict(getattr(app.b, "visited", {}))
    await app.close()
    brain.terminate()
    try:
        brain.wait(10)
    except subprocess.TimeoutExpired:
        brain.kill()
    shutil.copy(tmp / "brain.log", d / "brain.log")
    runs = list((tmp / "runs").glob("*/events.jsonl"))
    if runs:
        shutil.copy(runs[0], d / "events.jsonl")
    shutil.rmtree(tmp, ignore_errors=True)
    import webtasks2 as w2
    jf = w2.judge if tid in w2.TASKS else wc.judge
    answer = (fin or {}).get("answer", "")
    j = jf(tid, final_url, final_text, answer, bool(fin and fin.get("ok")), visited)
    rec = {"tag": tag, "task": tid, "rep": rep, "success": j["success"], "false_finish": j["false_finish"],
           "ok": (fin or {}).get("ok"), "answer": answer, "error": err or (fin or {}).get("error"), "secs": round(secs, 1),
           "final_url": wc.dec(final_url), "actions": len(app.actions), "clicks": app.clicks, **talk, "mode": opt.mode}
    (d / "clicks.json").write_text(json.dumps(app.clicks, ensure_ascii=False, indent=1))
    wc.append(out, rec)
    nb = sum(c["verdict"] == "mismatch" for c in app.clicks)
    print(json.dumps({k: rec.get(k) for k in ("task", "rep", "success", "false_finish", "error", "secs", "actions",
                                              "to_first_action_s")} | {"blocked": nb}, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "talk"])
    ap.add_argument("--tasks", default="T1,T2,T3,T4,T5")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--no-namecheck", action="store_true")
    ap.add_argument("--no-partial", action="store_true")
    ap.add_argument("--speech", type=float, default=2.0)
    ap.add_argument("--lead", type=float, default=0.8)
    ap.add_argument("--timeout", type=float, default=960)
    opt = ap.parse_args()
    RES.mkdir(parents=True, exist_ok=True)
    out = RES / f"{opt.tag}.jsonl"
    for rep in range(1, opt.reps + 1):
        for tid in opt.tasks.split(","):
            asyncio.run(one(tid, rep, opt.tag, opt, out))


if __name__ == "__main__":
    main()
