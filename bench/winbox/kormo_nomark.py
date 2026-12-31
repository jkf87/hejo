"""FIX_accountguard_1 2: 로컬 모드(KORMo)에 테두리를 시키면 그릴 수 없는데도 엉뚱한 것을 누르고 성공으로 끝난다.
첫 판단에 주는 말에 한 줄을 더하면 글로 답하고 끝내는지 잰다. 실험 스크립트만(실제 모델은 작업반장이 돌린다).

견줄 안(요청은 안마다 5개, 모두 10개):
  base  지금과 같다.
  note  첫 판단의 지시 글 끝에 NOTE 한 줄을 더한다(말에서 낱말을 골라 바로 실행하는 지름길은 만들지 않는다).
좋음 = 첫 호출이 finished(글로 답) 또는 fail. 나쁨 = click·type 처럼 페이지를 바꿀 수 있는 동작.

안전·시간은 kormo_mark.py 와 같다: 요청마다 /slots 확인(바쁘면 6초 기다린 뒤 건너뜀, 못 읽으면 아무것도 안 보냄), 전체 110초, 요청 25초.

  uv run --project brain python bench/winbox/kormo_nomark.py --base-url http://<서버>:<포트>/v1   # 실제(작업반장)
  uv run --project brain python bench/winbox/kormo_nomark.py --fake                               # 가짜 서버로 스크립트만 확인
결과: bench/winbox/out/kormo_nomark.json (--fake 면 kormo_nomark_fake.json)
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import threading
import time
import urllib.parse
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import kormo_mark as km
from hejo import kormo

NOTE = ("Note: this app cannot draw marks or outlines on the screen (이 판은 화면에 표시를 그릴 수 없다). "
        "Find what was asked, then answer with it in text using `finished` and stop (찾은 것을 글로 답하고 끝내라).")
GOOD = {"finished", "fail"}
CHANGES = {"click", "double_click", "right_click", "type", "drag", "hotkey", "clear", "upload", "goto"}


def one(arm, page, tid, say, box, base_url, deadline):
    system, tools = kormo.load_assets()
    p = kormo.KormoPlanner(base_url=base_url, assets=(system, tools), max_tokens=km.MAX_TOKENS)
    spec = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
    png, size = km.page_png(page)
    url = f"http://127.0.0.1:8000/{page}.html"
    text = say + ("\n" + NOTE if arm == "note" else "")
    msgs = [{"role": "system", "content": system}, p._first_user(text, png, {"url": url, "tabs": [{"url": url, "active": True}]}, size)]
    t0 = time.monotonic()
    call = kormo._Call(p.host, p.port, p._body(msgs), timeout=km.PER_REQ_S + 5)
    call.wait(max(1.0, min(km.PER_REQ_S, deadline - t0)))
    rec = {"arm": arm, "page": page, "target": tid}
    if not call.done.is_set():
        call.cancel()
        call.wait(3)
        return {**rec, "error": "timeout", "secs": round(time.monotonic() - t0, 1)}
    rec["secs"] = round(time.monotonic() - t0, 1)
    if call.err:
        return {**rec, "error": str(call.err)[:200]}
    try:
        name, a = kormo.parse_call(call.text, spec)
    except ValueError as e:
        return {**rec, "error": f"parse: {e}"}
    rec.update(tool=name, good=name in GOOD, changes_page=name in CHANGES,
               answer_len=len(str(a.get("answer") or "")) if name in GOOD else None)
    return rec


def run(base_url, out_path, arms=("base", "note")):
    u = urllib.parse.urlparse(base_url)
    host, port = u.hostname or "127.0.0.1", u.port or 80
    t_start = time.monotonic()
    deadline = t_start + km.TOTAL_S
    try:
        km.slots_idle(host, port)
    except Exception as e:  # noqa: BLE001
        print(f"/slots 를 읽지 못해 아무것도 보내지 않고 끝냄: {e}")
        return None
    recs = []
    for (page, tid, say, box) in km.targets():
        for arm in arms:
            if time.monotonic() > deadline - 3:
                recs.append({"arm": arm, "page": page, "target": tid, "error": "skipped: total time"})
                continue
            if not km.wait_idle(host, port, deadline):
                recs.append({"arm": arm, "page": page, "target": tid, "error": "skipped: server busy"})
                continue
            r = one(arm, page, tid, say, box, base_url, deadline)
            recs.append(r)
            print(f"{arm:5s} {page} {r.get('tool', r.get('error'))} 글로끝={r.get('good')} {r.get('secs')}초")
    summary = {}
    for arm in arms:
        done = [r for r in recs if r["arm"] == arm and "tool" in r]
        summary[arm] = {"answered": len(done), "ended_in_text": sum(r["good"] for r in done),
                        "changed_page": sum(r["changes_page"] for r in done),
                        "tools": {n: sum(1 for r in done if r["tool"] == n) for n in sorted({r["tool"] for r in done})}}
    res = {"base_url": base_url, "note": NOTE, "total_s": round(time.monotonic() - t_start, 1), "summary": summary, "records": recs}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print(f"→ {out_path} ({res['total_s']}초)")
    return res


def fake():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), km._Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    km._Fake.busy_left = 2
    try:
        return run(f"http://127.0.0.1:{srv.server_port}/v1", km.OUT / "kormo_nomark_fake.json")
    finally:
        srv.shutdown()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url")
    ap.add_argument("--fake", action="store_true")
    a = ap.parse_args()
    if not (km.PAGES / "truth.json").exists() or not (km.PAGES / "page1.jpg").exists():
        raise SystemExit("시험 페이지가 없다: uv run --project brain python bench/box/make_pages.py")
    if a.fake:
        fake()
    elif a.base_url:
        run(a.base_url.rstrip("/"), km.OUT / "kormo_nomark.json")
    else:
        raise SystemExit("--base-url 또는 --fake")
