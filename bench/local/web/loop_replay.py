#!/usr/bin/env python3
"""모델 없이 되돌려 보기: 같은 자리 헛누르기 고리 찾기(kormo.LoopGuard)를 지난 기록에 돌린다.

두 가지 기록을 읽는다.
 A) 걸음별 화면이 있는 기록(kormo_*/<과제>_r<n>/steps.json + sNN.png): 실제 LoopGuard 규칙을 그대로 돌린다.
    sNN.png = NN번째 걸음을 정하기 전 화면, 동작 뒤 화면 = s(NN+1).png(마지막 걸음은 final.png).
    좌표(args)는 0~1000 → 잘린 그림 1280x720 픽셀로 바꾼다.
 B) live_app/*/<과제>_r<n>/events.jsonl: 걸음별 화면이 /tmp 에서 지워져 없다. 동작 자리·주소(clicks.json)만으로 센다.
    「화면 그대로」를 알 수 없어 화면이 늘 그대로라고 본 상한(걸릴 수 있는 최대)이다.

성공/실패는 같은 이름의 .jsonl(success 필드)에서 읽는다.
쓰는 법: brain/.venv/bin/python bench/local/web/loop_replay.py [--results DIR] [--md 파일]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "brain" / "src"))
from PIL import Image  # noqa: E402

from hejo import kormo  # noqa: E402
from hejo.kormo import LOOP_KINDS, LOOP_NOTE_AT, LOOP_STOP_AT, LoopGuard, _small  # noqa: E402

DEFAULT = HERE.parents[1] / "results/kormo"
W, H = 1280, 720


def load_success(jsonl):
    out = {}
    if not os.path.exists(jsonl):
        return out
    for l in open(jsonl, encoding="utf-8"):
        l = l.strip()
        if l:
            r = json.loads(l)
            out[(r.get("task"), r.get("rep"))] = r      # 같은 칸이 여러 번이면 마지막 것
    return out


def run_guard(acts, urls, grays, smalls):
    """acts[i]: (종류, 자리) 또는 None. urls[i]: i번째 걸음 전 주소(n+1개). grays/smalls: 화면(n+1개, 없으면 None).
    돌려주는 값: 걸음마다 센 횟수 목록."""
    g, ns = LoopGuard(), []
    for i, act in enumerate(acts):
        ns.append(g.observe(act, urls[i], urls[i + 1], 0, 0, grays[i], grays[i + 1], smalls[i], smalls[i + 1]))
    return ns


def screen_run(d):
    steps = json.load(open(os.path.join(d, "steps.json"), encoding="utf-8"))
    if not steps:
        return None
    shots = sorted(glob.glob(os.path.join(d, "s[0-9][0-9].png")))
    seq = []
    for i in range(len(steps) + 1):
        p = os.path.join(d, f"s{i:02d}.png")
        if not os.path.exists(p) and i == len(steps):
            p = os.path.join(d, "final.png")
        seq.append(p if os.path.exists(p) else None)
    ims = [Image.open(p).convert("RGB") if p else None for p in seq]
    grays = [im.convert("L") if im is not None else None for im in ims]
    smalls = [_small(im) if im is not None else None for im in ims]
    acts, urls, ptr = [], [], None
    for s in steps:
        a, nm = s.get("args") or {}, s.get("name")
        pos = None
        if nm in ("click", "double_click", "right_click", "focus") and "x" in a:
            ptr = pos = (a["x"] / 1000 * W, a["y"] / 1000 * H)
        elif nm == "type":
            pos = ptr
        acts.append((nm, pos) if nm in LOOP_KINDS and pos is not None else None)
        urls.append(s.get("url") or (urls[-1] if urls else ""))
    urls.append(urls[-1] if urls else "")                 # 마지막 동작 뒤 주소는 알 수 없으니 그대로로 본다
    if not all(grays[:-1]):
        return None
    if grays[-1] is None:
        grays[-1], smalls[-1] = grays[-2], smalls[-2]
    # 동작이 실패 글을 받은 걸음(feedback 이 Failed)은 센 것을 0으로
    for i, s in enumerate(steps):
        fb = s.get("feedback") or ""
        if acts[i] and (fb.startswith("Failed") or "Nothing was clicked" in fb):
            acts[i] = None
    return steps, run_guard(acts, urls, grays, smalls)


def app_run(d):
    """live_app 한 실행: (걸음 수, 센 횟수 목록). 화면 없이 자리·주소만 본다."""
    ev = [json.loads(l) for l in open(os.path.join(d, "events.jsonl"), encoding="utf-8") if l.strip()]
    try:
        clicks = json.load(open(os.path.join(d, "clicks.json"), encoding="utf-8"))
    except OSError:
        clicks = []
    results = {}
    for e in ev:
        if e["type"] == "result":
            results.setdefault(e["id"], True)
            if not e.get("ok", True):
                results[e["id"]] = False
    acts, urls, ptr, ci, url = [], [], None, 0, ""
    for e in ev:
        if e["type"] != "actions":
            continue
        items = e["items"]
        it = items[0] if items else {}
        pos, kind = None, None
        if it.get("op") == "click":
            ptr = pos = (it["x"], it["y"]); kind = "click"
            if ci < len(clicks) and clicks[ci].get("url"):
                url = clicks[ci]["url"]
            ci += 1
        elif it.get("op") == "text":
            pos, kind = ptr, "type"
        ok = all(results.get(i["id"], True) for i in items)
        acts.append((kind, pos) if kind and pos is not None and ok else None)
        urls.append(url)
    urls.append(url)
    g, ns, blank = LoopGuard(), [], Image.new("L", (160, 90))
    for i, act in enumerate(acts):
        if act is None:
            g.reset(); ns.append(0); continue
        # 화면 그대로(상한 가정): 그림 대신 같은 빈 그림
        ns.append(g.observe(act, urls[i], urls[i + 1], 0, 0, None, None, blank, blank))
    return len(acts), ns


def summarize(ns):
    first4 = next((i for i, n in enumerate(ns) if n >= LOOP_NOTE_AT), None)
    first8 = next((i for i, n in enumerate(ns) if n >= LOOP_STOP_AT), None)
    return max(ns, default=0), first4, first8


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(DEFAULT))
    ap.add_argument("--md", default="")
    ap.add_argument("--global-thr", type=float)
    ap.add_argument("--local-thr", type=float)
    a = ap.parse_args()
    if a.global_thr is not None:
        kormo.LOOP_GLOBAL = a.global_thr
    if a.local_thr is not None:
        kormo.LOOP_LOCAL = a.local_thr
    root = pathlib.Path(a.results)
    rows = []
    # A) 화면 있는 기록
    for jl in sorted(root.glob("kormo_*.jsonl")):
        sub = jl.with_suffix("")
        succ = load_success(str(jl))
        for d in sorted(p for p in sub.glob("*_r*") if (p / "steps.json").exists()):
            task, rep = d.name.rsplit("_r", 1)
            r = succ.get((task, int(rep)))
            out = screen_run(str(d))
            if out is None or r is None:
                continue
            steps, ns = out
            rows.append(dict(src="화면", run=f"{sub.name}/{d.name}", success=bool(r.get("success")), steps=len(steps),
                             ns=ns, term=r.get("terminal") or r.get("error") or ""))
    # B) live_app
    for jl in sorted((root / "live_app").glob("*.jsonl")):
        sub = jl.with_suffix("")
        succ = load_success(str(jl))
        for d in sorted(p for p in sub.glob("*_r*") if (p / "events.jsonl").exists()):
            task, rep = d.name.rsplit("_r", 1)
            r = succ.get((task, int(rep)))
            if r is None:
                continue
            n, ns = app_run(str(d))
            rows.append(dict(src="자리만", run=f"live_app/{sub.name}/{d.name}", success=bool(r.get("success")), steps=n,
                             ns=ns, term=r.get("error") or ""))
    lines = []
    emit = lines.append
    emit(f"규칙: 같은 자리 {kormo.LOOP_NEAR}px · 전체 화면 변화 < {kormo.LOOP_GLOBAL} · 누른 자리 둘레 변화 ≤ {kormo.LOOP_LOCAL} · "
         f"알림 {LOOP_NOTE_AT}번째 · 멈춤 {LOOP_STOP_AT}번째")
    for src in ("화면", "자리만"):
        rs = [r for r in rows if r["src"] == src]
        if not rs:
            continue
        succ = [r for r in rs if r["success"]]
        fail = [r for r in rs if not r["success"]]
        st = lambda r: summarize(r["ns"])
        s4 = [r for r in succ if st(r)[1] is not None]
        s8 = [r for r in succ if st(r)[2] is not None]
        f4 = [r for r in fail if st(r)[1] is not None]
        f8 = [r for r in fail if st(r)[2] is not None]
        saved = sum(r["steps"] - (st(r)[2] + 1) for r in f8)
        emit("")
        emit(f"## {src} 기록: 실행 {len(rs)}개 (성공 {len(succ)} · 실패 {len(fail)})")
        emit(f"- 성공한 실행에서 4번째 알림 {len(s4)}번 · 8번째 멈춤 {len(s8)}번")
        emit(f"- 실패한 실행에서 4번째 알림 {len(f4)}번 · 8번째 멈춤 {len(f8)}번 · 멈췄다면 아꼈을 걸음 {saved}")
        emit("")
        emit("| 실행 | 결과 | 걸음 | 가장 센 횟수 | 4번째 알림 걸음 | 8번째 멈춤 걸음 | 아낀 걸음 |")
        emit("|---|---|---|---|---|---|---|")
        for r in rs:
            mx, f4_, f8_ = st(r)
            if mx < 2 and not r["term"].startswith("limit"):
                continue
            sv = r["steps"] - (f8_ + 1) if f8_ is not None else ""
            emit(f"| {r['run']} | {'성공' if r['success'] else '실패'} | {r['steps']} | {mx} | "
                 f"{'' if f4_ is None else f4_ + 1} | {'' if f8_ is None else f8_ + 1} | {sv} |")
    txt = "\n".join(lines)
    print(txt)
    if a.md:
        pathlib.Path(a.md).write_text(txt + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
