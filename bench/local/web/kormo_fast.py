"""FIX_kormo_1: KORMo 하네스 속도 고치기. 기준(kormo_run.py)과 같은 형식에, 켜고 끌 수 있는 고침만 더한다.

uv run --project ../../../brain --with playwright==1.64.0 python kormo_fast.py --tag f1 --settle smart --noop
  --settle fixed|smart  fixed = 기준(동작 뒤 1000+300ms 고정), smart = 화면이 두 번 연속 같으면 바로(0.15~3초, 이동 8초)
  --noop                헛걸음 알리기(화면 그대로·굴리기 끝·같은 헛동작 3번·화면 없는 브라우저에서 안 되는 키)
  --routes FILE         길 기억(KORMo 자기 궤적에서 뽑은 사이트별 「처음 주소 → 도착 주소」 한 줄). 따로 잰다
  --cache-prompt 0|1    기본 1
피드백 문장은 HARNESS §5 꼴을 지키고, 고침은 끝에 한 문장만 더한다. 과제 답·사이트별 힌트는 넣지 않는다.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import pathlib
import sys
import time
import urllib.parse

from PIL import Image, ImageChops

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import kormo_run as kr  # noqa: E402
import webcommon as wc  # noqa: E402

# 화면 없는 크로미움에서 아무 일도 안 일어나는 브라우저 UI 키
UI_KEYS = {("control", "f"), ("meta", "f"), ("control", "l"), ("meta", "l"), ("f6",), ("control", "t"), ("meta", "t"),
           ("control", "n"), ("meta", "n"), ("control", "w"), ("meta", "w"), ("control", "tab"),
           ("control", "shift", "tab"), ("alt", "d"), ("control", "d"), ("control", "h"), ("control", "j")}

SCROLLER_JS = """([x, y]) => {
  let el = document.elementFromPoint(x, y);
  while (el && el !== document.body && el !== document.documentElement) {
    const s = getComputedStyle(el);
    if (/(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 2)
      return [el.scrollTop, el.scrollHeight - el.clientHeight, el.scrollLeft];
    el = el.parentElement;
  }
  const d = document.scrollingElement || document.documentElement;
  return [d.scrollTop, d.scrollHeight - window.innerHeight, d.scrollLeft];
}"""


def drop_images_keep_line(content):
    """FIX 1: 그림만 빼고 `screenshot:` 줄 글은 남긴다. 갈라지는 자리가 서버의 「그림 앞 체크포인트」 뒤로 가서 기록을 다시 읽지 않는다.
    (제작자 형식은 이 줄도 뺀다. 형식에서 한 줄 벗어난다)"""
    return [{"type": "text", "text": "".join(c["text"] for c in content if c["type"] == "text").replace("screenshot:\n\n</observation>", "screenshot:\n</observation>")}]


async def small(page) -> Image.Image | None:
    try:
        b = await page.screenshot(type="jpeg", quality=40, timeout=5000)
        return Image.open(io.BytesIO(b)).convert("L").resize((160, 90))
    except Exception:
        return None


def diff(a, b) -> float:
    if a is None or b is None:
        return 1.0
    d = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)
    return sum(1 for v in d.get_flattened_data() if v) / (160 * 90)


async def smart_settle(b: wc.Browser, url0: str, min_s: float = 0.35):
    """화면이 세 번 연속 같으면 끝(0.15초 간격). 최소 min_s(굴리기 0.5초), 최대 3초, 주소가 바뀌었으면 8초.
    첫 판(두 번 연속, 최소 0.15초)은 부드러운 굴리기가 시작되기 전에 끝나 낡은 화면이 10%였다."""
    t0 = time.monotonic()
    await asyncio.sleep(min_s)
    prev = await small(b.page)
    same_n = 0
    while True:
        limit = 8.0 if b.page.url != url0 else 3.0
        if time.monotonic() - t0 >= limit:
            break
        await asyncio.sleep(0.15)
        cur = await small(b.page)
        same_n = same_n + 1 if diff(prev, cur) < 0.003 else 0
        if same_n >= 2:
            if b.page.url == url0:
                break
            try:   # 이동했으면 문서가 서기까지는 본다
                st = await b.page.evaluate("document.readyState")
            except Exception:
                st = "loading"
            if st != "loading":
                break
        prev = cur
    await b.remember()
    return time.monotonic() - t0


async def execute(b: wc.Browser, name, a, opt, memo):
    """기준 execute 와 같은 동작. settle 과 헛걸음 알림만 다르다."""
    page = b.page
    px = lambda x, y: (x / 1000 * wc.W, y / 1000 * wc.H)  # noqa: E731
    before, url0 = len(b.ctx.pages), page.url
    keys = tuple(k.lower() for k in a.get("keys", [])) if name == "hotkey" else ()
    if opt.noop and name == "hotkey" and (keys in UI_KEYS or tuple(sorted(keys)) in {tuple(sorted(k)) for k in UI_KEYS}):
        return (f"Failed: `hotkey` execution failed: {a['keys']} controls the browser's own window (find bar, address "
                f"bar or tabs), which is not available here. Use the goto, new_tab, switch_tab or close_tab tools, or "
                f"read the page directly."), 0.0
    shot0 = await small(page) if opt.noop else None
    FOCUS_JS = "() => { const e = document.activeElement; return e ? e.tagName + '#' + (e.id || '') + '.' + (e.name || '') : ''; }"
    foc0 = await page.evaluate(FOCUS_JS) if opt.noop else None
    sc0 = None
    if name in ("click", "double_click", "right_click", "hover", "focus"):
        b.last_xy = px(a["x"], a["y"])
    if opt.noop and name == "scroll":
        try:
            sc0 = await page.evaluate(SCROLLER_JS, list(getattr(b, "last_xy", (wc.W / 2, wc.H / 2))))
        except Exception:
            sc0 = None
    try:
        if name in ("click", "double_click", "right_click"):
            x, y = px(a["x"], a["y"])
            await page.mouse.click(x, y, button="right" if name == "right_click" else "left",
                                   click_count=2 if name == "double_click" else 1)
            fb = f"Succeed: `{name}` at ({a['x']}, {a['y']}) executed."
        elif name in ("hover", "focus"):
            x, y = px(a["x"], a["y"])
            await page.mouse.move(x, y)
            if name == "focus":
                await page.evaluate("([x,y]) => document.elementFromPoint(x,y)?.focus()", [x, y])
            fb = f"Succeed: `{name}` at ({a['x']}, {a['y']}) executed."
        elif name == "drag":
            await page.mouse.move(*px(a["x"], a["y"])); await page.mouse.down()
            await page.mouse.move(*px(a["x2"], a["y2"]), steps=10); await page.mouse.up()
            fb = "Succeed: `drag` executed."
        elif name == "type":
            await page.keyboard.type(a["text"], delay=30)
            fb = f'Succeed: `type` typed "{a["text"][:200]}".'
        elif name == "clear":
            await page.keyboard.press("Control+A"); await page.keyboard.press("Backspace")
            fb = "Succeed: `clear` executed."
        elif name == "hotkey":
            await page.keyboard.press("+".join(a["keys"]))
            fb = f"Succeed: `hotkey` {a['keys']} executed."
        elif name == "scroll":
            dx, dy = a.get("scroll_dx", 0), a["scroll_dy"]
            await page.mouse.move(*getattr(b, "last_xy", (wc.W / 2, wc.H / 2)))
            await page.mouse.wheel(dx, dy)
            fb = f"Succeed: `scroll` by (dx={dx}, dy={dy}) executed."
        elif name == "wait":
            await asyncio.sleep(min(float(a["seconds"]), 15))
            return f"Succeed: waited {float(a['seconds'])} seconds.", 0.0
        elif name == "goto":
            await page.goto(a["url"], timeout=60000)
            if memo.get("_early"):
                await memo["_early"]("goto", None, before, url0)
            st = await smart_settle(b, url0) if opt.settle == "smart" else (await b.settle(500)) or 0.8
            return f"Succeed: `goto` navigated to {wc.dec(page.url)}.", st
        elif name in ("go_back", "go_forward"):
            await getattr(page, name)()
            fb = f"Succeed: `{name}` executed."
        elif name == "new_tab":
            b.page = await b.ctx.new_page()
            return f"Succeed: `new_tab` opened blank tab (tab {b.ctx.pages.index(b.page)}).", 0.0
        elif name == "switch_tab":
            b.page = b.ctx.pages[int(a["index"])]; await b.page.bring_to_front()
            return f"Succeed: `switch_tab` switched to tab {a['index']} ({wc.dec(b.page.url)}).", 0.0
        elif name == "close_tab":
            await page.close(); b.page = b.ctx.pages[-1]
            return "Succeed: `close_tab` executed.", 0.0
        elif name == "upload":
            return "Failed: `upload` execution failed: not supported by this harness", 0.0
        elif name == "unknown":
            return "No action executed.", 0.0
        else:
            raise ValueError(name)
    except Exception as e:  # noqa: BLE001
        return f"Failed: `{name}` execution failed: {str(e)[:300]}", 0.0
    if opt.settle == "smart":
        await asyncio.sleep(0.05)
        if memo.get("_early"):
            await memo["_early"](name, fb, before, url0)
        new = b.follow_new(before)
        st = await smart_settle(b, url0 if not new else "", 0.5 if name == "scroll" else 0.35)
    else:
        await page.wait_for_timeout(1000)
        new = b.follow_new(before)
        await b.settle(300)
        st = 1.3
    if new:
        await b.page.bring_to_front()
        fb += f" New tab opened (tab {len(b.ctx.pages) - 1})."
    elif page.url != url0:
        fb += f" Page navigated to {wc.dec(page.url)}."
    elif name.endswith("click"):
        fb += " Note: no visible navigation or new tab detected."
    if opt.noop and not new and page.url == url0:
        same = diff(shot0, await small(page)) < 0.003
        try:
            if same and await page.evaluate(FOCUS_JS) != foc0:
                same = False          # 입력 칸에 초점만 들어간 경우는 바뀐 것으로 본다
        except Exception:
            pass
        extra = ""
        if name == "scroll" and sc0 is not None:
            try:
                sc1 = await page.evaluate(SCROLLER_JS, list(getattr(b, "last_xy", (wc.W / 2, wc.H / 2))))
            except Exception:
                sc1 = None
            if sc1 is not None and abs(sc1[0] - sc0[0]) < 1 and abs(sc1[2] - sc0[2]) < 1:
                if sc1[1] <= 0:
                    extra = " The page did not move: the pointer is over a part that does not scroll here."
                else:
                    end = "the bottom" if a["scroll_dy"] > 0 and sc1[0] >= sc1[1] - 2 else \
                          "the top" if a["scroll_dy"] < 0 and sc1[0] <= 1 else "a position it cannot leave"
                    extra = (f" The page did not move: it is already at {end} "
                             f"(position {int(sc1[0])} of {int(sc1[1])} px).")
        elif same and name in ("click", "double_click", "right_click", "hover", "focus", "hotkey", "drag", "clear", "go_back", "go_forward"):
            extra = " The screen did not change after this action."
        if extra:
            sig = (name, round(a.get("x", 0) / 25), round(a.get("y", 0) / 25), json.dumps(a.get("keys")), a.get("scroll_dy", 0) > 0)
            memo[sig] = memo.get(sig, 0) + 1
            if memo[sig] >= 3:
                extra += " This same action has now had no effect 3 times; try a different approach."
            fb += extra
    return fb, st


def raw_start(msgs, max_tokens):
    """TASK_kormolive 2: 틀을 펼친 /completion 을 뒤에서 시작한다(끊기 가능). 채팅 주소와 같은 토큰."""
    import re as _re
    import live_bench as lb
    if lb._MK is None:
        lb._MK = lb._get("/props")["media_marker"]
    p = lb._get("/apply-template", {"messages": msgs, "tools": kr.TOOLS, "chat_template_kwargs": {"enable_thinking": True}})["prompt"]
    p = _re.sub(r"<__media_[A-Za-z0-9]+__>", lb._MK, p)
    imgs = [c["image_url"]["url"].split(",", 1)[1] for m in msgs if isinstance(m["content"], list)
            for c in m["content"] if c.get("type") == "image_url"]
    return lb.Req({"prompt": {"prompt_string": p, "multimodal_data": imgs}, "n_predict": max_tokens, "temperature": 0.6,
                   "top_p": 0.95, "top_k": 20, "repeat_penalty": 1.0, "presence_penalty": 0, "cache_prompt": True, "stream": True})


def raw_done(req, t_ask):
    req.wait()
    if req.err:
        raise RuntimeError(req.err)
    tm = req.timings or {}
    return "<think>\n" + req.text, {"wall_s": round(req.end - t_ask, 2), "prompt_ms": tm.get("prompt_ms"),
                                    "predicted_ms": tm.get("predicted_ms"), "prompt_n": tm.get("prompt_n"),
                                    "predicted_n": tm.get("predicted_n"), "finish": None}


def site(u: str) -> str:
    return urllib.parse.urlparse(u).netloc


async def one(tid, rep, tag, opt, out, tasks):
    start, task = tasks[tid]
    d = wc.RES / f"kormo_{tag}" / f"{tid}_r{rep}"
    d.mkdir(parents=True, exist_ok=True)
    b = wc.Browser()
    t0 = time.monotonic()
    steps, calls, err, answer, terminal, fmt_err, stale, settle_s = [], [], None, "", None, 0, 0, []
    memo: dict = {}
    spec_req = None
    extra_req = {} if opt.cache_prompt else {"cache_prompt": False}
    try:
        await b.start(start)
        shot = await b.shot()
        (d / "s00.png").write_bytes(shot)
        first = await kr.observation(b, shot)
        req = task
        if opt.routes:
            r = json.loads(pathlib.Path(opt.routes).read_text()).get(site(start))
            if r:
                req = task + "\n" + r
        if opt.form == "na2":   # TASK_kormolive 나: 관찰(그림) → 지시
            first[-1]["text"] += f"\n<user_request>\n{req}\n</user_request>"
        else:
            first[0]["text"] = f"<user_request>\n{req}\n</user_request>\n" + first[0]["text"]
        msgs = [{"role": "system", "content": kr.SYSTEM}, {"role": "user", "content": first}]
        for step in range(wc.MAX_STEPS):
            if time.monotonic() - t0 > wc.MAX_SECONDS:
                err = "time limit"; break
            seen = await small(b.page)
            early = {}
            if opt.raw:
                t_ask = time.monotonic()
                req = spec_req if spec_req is not None else raw_start(msgs, opt.max_tokens)
                spec_req = None
                text, tm = await asyncio.to_thread(raw_done, req, t_ask)
            else:
                msg, tm = kr.call(msgs, opt.model, "auto", opt.max_tokens, extra_req)
                text = kr.restore(msg)
            calls.append(tm)
            now_ = await small(b.page)
            if diff(seen, now_) > 0.02:      # 모델이 생각하는 동안 화면이 더 바뀌었다 = 낡은 화면을 보고 판단
                stale += 1
            msgs.append({"role": "assistant", "content": text})
            t_act = time.monotonic()
            try:
                name, args = kr.parse_call(text)
            except ValueError as e:
                fmt_err += 1
                fb = f"Failed: invalid tool call ({e})."
                steps.append({"step": step, "raw": text, "parse_error": str(e), **tm})
            else:
                steps.append({"step": step, "name": name, "args": args, "text": text, "url": b.page.url, **tm})
                if name in kr.TERMINAL:
                    terminal, answer = name, str(args.get("answer", ""))
                    break
                if opt.overlap:
                    async def _early(nm, fb0, before, url0, _a=args):
                        # 동작 직후 화면으로 다음 판단을 먼저 시작한다. 새 탭이 열렸으면 하지 않는다.
                        if len(b.ctx.pages) != before:
                            return
                        p = b.page
                        if nm == "goto":
                            fbe = f"Succeed: `goto` navigated to {wc.dec(p.url)}."
                        else:
                            fbe = fb0 + (f" Page navigated to {wc.dec(p.url)}." if p.url != url0 else
                                         " Note: no visible navigation or new tab detected." if nm.endswith("click") else "")
                        shot_e = await b.shot()
                        obs_e = await kr.observation(b, shot_e)
                        obs_e[0]["text"] = fbe + "\n" + obs_e[0]["text"]
                        ms = [dict(m) for m in msgs]
                        for m in ms:
                            if m["role"] in ("user", "tool") and isinstance(m["content"], list):
                                m["content"] = kr.drop_images(m["content"])
                        ms.append({"role": "tool", "content": obs_e})
                        early.update(fb=fbe, small=await small(p), shot=shot_e, msgs=ms, url=p.url,
                                     req=await asyncio.to_thread(raw_start, ms, opt.max_tokens), t=time.monotonic())
                    memo["_early"] = _early
                fb, st = await execute(b, name, args, opt, memo)
                memo.pop("_early", None)
                settle_s.append(round(st, 2))
                steps[-1]["feedback"] = fb
            if early:
                same_ = early["fb"] == fb and b.page.url == early["url"] and diff(early["small"], await small(b.page)) < 0.003
                steps[-1]["overlap"] = "hit" if same_ else "miss"
                if same_:
                    msgs[:] = early["msgs"]
                    spec_req = early["req"]
                    (d / f"s{step + 1:02d}.png").write_bytes(early["shot"])
                else:
                    early["req"].cancel()
                    early = {}
            if not early:
                for m in msgs:
                    if m["role"] in ("user", "tool") and isinstance(m["content"], list):
                        m["content"] = (drop_images_keep_line if opt.keep_line else kr.drop_images)(m["content"])
                shot = await b.shot()
                (d / f"s{step + 1:02d}.png").write_bytes(shot)
                obs = await kr.observation(b, shot)
                obs[0]["text"] = fb + "\n" + obs[0]["text"]
                msgs.append({"role": "tool", "content": obs})
            steps[-1]["outside_s"] = round(time.monotonic() - t_act, 2)
            if wc.BLOCK_RE.search((await b.text())[:3000]):
                err = "blocked"; break
        else:
            err = "step limit"
        await b.remember()
        final_url, final_text = b.page.url, await b.text()
    except Exception as e:  # noqa: BLE001
        err = f"harness: {e.__class__.__name__}: {str(e)[:300]}"
        final_url, final_text = getattr(getattr(b, "page", None), "url", ""), ""
    secs = time.monotonic() - t0
    try:
        (d / "final.png").write_bytes(await b.shot())
    except Exception:
        pass
    (d / "final.txt").write_text(final_text)
    visited = dict(getattr(b, "visited", {}))
    await b.close()
    import webtasks2
    jf = webtasks2.judge if tid in webtasks2.TASKS else wc.judge
    j = jf(tid, final_url, final_text, answer, terminal == "finished", visited)
    rec = {"model": "kormo", "tag": tag, "opts": vars(opt), "task": tid, "rep": rep, "success": j["success"],
           "false_finish": j["false_finish"], "terminal": terminal, "answer": answer, "error": err,
           "judge": j, "start_url": start, "final_url": wc.dec(final_url), "secs": round(secs, 1),
           "steps": len(steps), "fmt_errors": fmt_err, "stale": stale, "settle_s": settle_s,
           "call_wall_s": [c["wall_s"] for c in calls], "prompt_ms": [c["prompt_ms"] for c in calls],
           "predicted_ms": [c["predicted_ms"] for c in calls], "prompt_n": [c["prompt_n"] for c in calls],
           "predicted_n": [c["predicted_n"] for c in calls],
           "overlap": [s_.get("overlap") for s_ in steps if s_.get("overlap")],
           "outside_s": [s_.get("outside_s") for s_ in steps if s_.get("outside_s") is not None]}
    (d / "steps.json").write_text(json.dumps(steps, ensure_ascii=False, indent=1))
    wc.append(out, rec)
    print(json.dumps({k: rec[k] for k in ("task", "rep", "success", "false_finish", "terminal", "error", "secs",
                                           "steps", "stale")}, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="T1,T2,T3,T4,T5")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--model", default="KORMo-Web-9B")
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--settle", default="fixed", choices=["fixed", "smart"])
    ap.add_argument("--noop", action="store_true")
    ap.add_argument("--routes", default="")
    ap.add_argument("--cache-prompt", type=int, default=1)
    ap.add_argument("--keep-line", action="store_true", help="FIX 1: 지난 관찰의 screenshot: 줄을 남김")
    ap.add_argument("--raw", action="store_true", help="TASK_kormolive: 틀을 펼친 /completion 으로 묻는다")
    ap.add_argument("--overlap", action="store_true", help="TASK_kormolive 2: 동작 직후 화면으로 판단을 먼저 시작(--raw 필요)")
    ap.add_argument("--form", default="ga", choices=["ga", "na2"], help="TASK_kormolive: 첫 메시지 순서")
    ap.add_argument("--min-free-gb", type=float, default=1.0)
    opt = ap.parse_args()
    if opt.overlap:
        opt.raw = True
    import webtasks2
    tasks = {**wc.TASKS, **webtasks2.TASKS}
    out = wc.RES / f"kormo_{opt.tag}.jsonl"
    for rep in range(1, opt.reps + 1):
        for tid in opt.tasks.split(","):
            free = wc.e_free_gb()
            if free is not None and free < opt.min_free_gb:
                print("E: below limit, stop"); sys.exit(3)
            asyncio.run(one(tid, rep, opt.tag, opt, out, tasks))


if __name__ == "__main__":
    main()
