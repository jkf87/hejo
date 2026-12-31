"""KORMo-Web-9B 시험장: 제작자 HARNESS.md·examples/agent_playwright.py 형식 그대로(llama.cpp 서버).

uv run --project ../../../brain --with playwright==1.64.0 python kormo_run.py --tasks T1,T2 --reps 1 --tag first
바뀐 점(형식 밖): ① 판단 시간을 재려고 urllib 로 직접 부른다 ② 화면·원자료를 저장한다
③ 걸음 30·15분 한도 ④ 새 탭은 webcommon.Browser 로 따른다. 피드백 글은 참조 구현과 같다.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import pathlib
import re
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import webcommon as wc  # noqa: E402

UP = wc.RES / "upstream"
if not UP.exists():  # 공개본에는 지난 측정 자료가 없으므로 브레인에 든 지시문을 쓴다.
    UP = pathlib.Path(__file__).resolve().parents[3] / "brain/src/hejo/assets/kormo"
SYSTEM = (UP / "system_prompt.md").read_text(encoding="utf-8").strip()
TOOLS = json.loads((UP / "tools.json").read_text(encoding="utf-8"))
SPEC = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}
TERMINAL = {"finished", "fail", "EXIT"}
BASE = "http://127.0.0.1:18080/v1"


def parse_call(text: str):
    body = re.sub(r"^.*</think>", "", text, flags=re.S)
    calls = re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", body, re.S)
    if len(calls) != 1:
        raise ValueError("exactly one tool call required")
    m = re.fullmatch(r"<function=([^>\s]+)>\s*(.*?)\s*</function>", calls[0], re.S)
    if not m or m[1] not in SPEC:
        raise ValueError("malformed or unknown tool call")
    name, props, args = m[1], SPEC[m[1]]["properties"], {}
    for key, value in re.findall(r"<parameter=([^>\s]+)>\n?(.*?)\n?</parameter>", m[2], re.S):
        args[key] = value if props.get(key, {}).get("type") == "string" else json.loads(value)
    missing = [k for k in SPEC[name].get("required", []) if k not in args]
    if missing:
        raise ValueError(f"missing args {missing}")
    return name, args


def restore(msg: dict) -> str:
    text = msg.get("content") or ""
    rc = msg.get("reasoning_content")
    if "<think>" not in text and "</think>" not in text and rc:
        text = f"<think>\n{rc}\n</think>\n\n{text}"
    if msg.get("tool_calls") and "<tool_call>" not in text:
        for tc in msg["tool_calls"]:
            args = json.loads(tc["function"].get("arguments") or "{}")
            params = "".join(f"<parameter={k}>\n{v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}\n</parameter>\n"
                             for k, v in args.items())
            text += f"\n\n<tool_call>\n<function={tc['function']['name']}>\n{params}</function>\n</tool_call>"
    return text


async def observation(b: wc.Browser, shot: bytes | None):
    pages = b.ctx.pages
    lines = ["<observation>", f"screen size: {wc.W} x {wc.H}", f"Current tab: {pages.index(b.page)}", "Available tabs:"]
    for i, p in enumerate(pages):
        lines.append(f"- Tab {i}{' (active)' if p is b.page else ''}: {wc.dec(p.url)[:300]}")
    lines += ["", f"url: {wc.dec(b.page.url)[:300]}"]
    if shot is None:
        return [{"type": "text", "text": "\n".join(lines) + "\n</observation>"}]
    png = base64.b64encode(shot).decode()
    return [{"type": "text", "text": "\n".join(lines) + "\nscreenshot:\n"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}},
            {"type": "text", "text": "\n</observation>"}]


def drop_images(content):
    out = [c for c in content if c["type"] == "text"]
    text = "".join(c["text"] for c in out).replace("\nscreenshot:\n\n</observation>", "\n</observation>")
    return [{"type": "text", "text": text}]


def call(msgs, model, tool_choice, max_tokens, extra=None):
    body = {"model": model, "messages": msgs, "tools": TOOLS, "tool_choice": tool_choice,
            "temperature": 0.6, "top_p": 0.95, "top_k": 20, "repeat_penalty": 1.0, "presence_penalty": 0,
            "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": True}, **(extra or {})}
    req = urllib.request.Request(BASE + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read())
    wall = time.time() - t0
    tm = d.get("timings") or {}
    return d["choices"][0]["message"], {"wall_s": round(wall, 2), "prompt_ms": tm.get("prompt_ms"),
                                         "predicted_ms": tm.get("predicted_ms"), "prompt_n": tm.get("prompt_n"),
                                         "predicted_n": tm.get("predicted_n"),
                                         "finish": d["choices"][0].get("finish_reason")}


async def execute(b: wc.Browser, name, a):
    page = b.page
    px = lambda x, y: (x / 1000 * wc.W, y / 1000 * wc.H)  # noqa: E731
    before, url0 = len(b.ctx.pages), page.url
    try:
        if name in ("click", "double_click", "right_click", "hover", "focus"):
            b.last_xy = px(a["x"], a["y"])   # 실제 브라우저처럼 포인터 자리를 기억(새 탭에서도 같은 자리)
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
            # 시험장 고침(first 회 T2): 새 탭의 Playwright 포인터는 (0,0)이라 굴리기가 안 먹었다
            await page.mouse.move(*getattr(b, "last_xy", (wc.W / 2, wc.H / 2)))
            await page.mouse.wheel(dx, dy)
            fb = f"Succeed: `scroll` by (dx={dx}, dy={dy}) executed."
        elif name == "wait":
            await asyncio.sleep(min(float(a["seconds"]), 15))
            fb = f"Succeed: waited {float(a['seconds'])} seconds."
        elif name == "goto":
            await page.goto(a["url"], timeout=60000)
            await b.settle(500)
            return f"Succeed: `goto` navigated to {wc.dec(page.url)}."
        elif name in ("go_back", "go_forward"):
            await getattr(page, name)()
            fb = f"Succeed: `{name}` executed."
        elif name == "new_tab":
            b.page = await b.ctx.new_page()
            return f"Succeed: `new_tab` opened blank tab (tab {b.ctx.pages.index(b.page)})."
        elif name == "switch_tab":
            b.page = b.ctx.pages[int(a["index"])]; await b.page.bring_to_front()
            return f"Succeed: `switch_tab` switched to tab {a['index']} ({wc.dec(b.page.url)})."
        elif name == "close_tab":
            await page.close(); b.page = b.ctx.pages[-1]
            return "Succeed: `close_tab` executed."
        elif name == "upload":
            return "Failed: `upload` execution failed: not supported by this harness"
        elif name == "unknown":
            return "No action executed."
        else:
            raise ValueError(name)
    except Exception as e:  # noqa: BLE001
        return f"Failed: `{name}` execution failed: {str(e)[:300]}"
    await page.wait_for_timeout(1000)
    if b.follow_new(before):
        await b.page.bring_to_front()
        await b.settle(300)
        return fb + f" New tab opened (tab {len(b.ctx.pages) - 1})."
    await b.settle(300)
    if page.url != url0:
        return fb + f" Page navigated to {wc.dec(page.url)}."
    return fb + (" Note: no visible navigation or new tab detected." if name.endswith("click") else "")


async def one(tid, rep, tag, model, tool_choice, max_tokens, out):
    start, task = wc.TASKS[tid]
    d = wc.RES / f"kormo_{tag}" / f"{tid}_r{rep}"
    d.mkdir(parents=True, exist_ok=True)
    b = wc.Browser()
    t0 = time.monotonic()
    steps, calls, err, answer, terminal, fmt_err = [], [], None, "", None, 0
    try:
        await b.start(start)
        shot = await b.shot()
        (d / "s00.png").write_bytes(shot)
        first = await observation(b, shot)
        first[0]["text"] = f"<user_request>\n{task}\n</user_request>\n" + first[0]["text"]
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": first}]
        for step in range(wc.MAX_STEPS):
            if time.monotonic() - t0 > wc.MAX_SECONDS:
                err = "time limit"; break
            msg, tm = call(msgs, model, tool_choice, max_tokens)
            calls.append(tm)
            text = restore(msg)
            msgs.append({"role": "assistant", "content": text})
            try:
                name, args = parse_call(text)
            except ValueError as e:
                fmt_err += 1
                fb = f"Failed: invalid tool call ({e})."
                steps.append({"step": step, "raw": text[-1500:], "parse_error": str(e), **tm})
            else:
                steps.append({"step": step, "name": name, "args": args, "think": text[:1500], **tm})
                if name in TERMINAL:
                    terminal, answer = name, str(args.get("answer", ""))
                    break
                fb = await execute(b, name, args)
                steps[-1]["feedback"] = fb
            for m in msgs:
                if m["role"] in ("user", "tool") and isinstance(m["content"], list):
                    m["content"] = drop_images(m["content"])
            shot = await b.shot()
            (d / f"s{step + 1:02d}.png").write_bytes(shot)
            obs = await observation(b, shot)
            obs[0]["text"] = fb + "\n" + obs[0]["text"]
            msgs.append({"role": "tool", "content": obs})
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
    j = wc.judge(tid, final_url, final_text, answer, terminal == "finished", visited)
    rec = {"model": "kormo", "tag": tag, "task": tid, "rep": rep, "success": j["success"],
           "false_finish": j["false_finish"], "terminal": terminal, "answer": answer, "error": err,
           "judge": j, "final_url": wc.dec(final_url), "secs": round(secs, 1), "steps": len(steps),
           "fmt_errors": fmt_err, "call_wall_s": [c["wall_s"] for c in calls],
           "prompt_ms": [c["prompt_ms"] for c in calls], "predicted_ms": [c["predicted_ms"] for c in calls],
           "prompt_n": [c["prompt_n"] for c in calls], "predicted_n": [c["predicted_n"] for c in calls]}
    (d / "steps.json").write_text(json.dumps(steps, ensure_ascii=False, indent=1))
    wc.append(out, rec)
    print(json.dumps({k: rec[k] for k in ("task", "rep", "success", "false_finish", "terminal", "answer", "error",
                                           "secs", "steps", "fmt_errors")}, ensure_ascii=False), flush=True)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="T1,T2,T3,T4,T5")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--model", default="KORMo-Web-9B")
    ap.add_argument("--tool-choice", default="auto")  # llama.cpp 는 none 이면 「도구 금지」 줄을 붙인다
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--min-free-gb", type=float, default=1.0)
    a = ap.parse_args()
    out = wc.RES / f"kormo_{a.tag}.jsonl"
    for rep in range(1, a.reps + 1):
        for tid in a.tasks.split(","):
            free = wc.e_free_gb()
            print(f"E: free {free:.2f} GB" if free is not None else "E: free ?", flush=True)
            if free is not None and free < a.min_free_gb:
                print("E: below limit, stop"); sys.exit(3)
            asyncio.run(one(tid, rep, a.tag, a.model, a.tool_choice, a.max_tokens, out))


if __name__ == "__main__":
    main()
