"""로컬 모델로 문제집을 푼다(화면 조작 없음). 브레인과 같은 코드(build_prompt·OpenAIClient·parse)를 쓴다.

uv run --project ../../brain python run.py --base-url http://127.0.0.1:18080/v1 --model UI-Mate-9B \
    --mode json --tag uimate-json [--ids R01,R07] [--limit N]
mode: json(우리 JSON 형식, 스키마 강제) | uimate | fara (카드 권장 도구 형식)
"""
from __future__ import annotations

import argparse
import os
import json
import pathlib
import sys
import time
import urllib.request

from PIL import Image

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

from grade import grade  # noqa: E402
import native  # noqa: E402
from hejo import codex_client as cc  # noqa: E402
from hejo.planner import SCHEMA, SYSTEM, Step, build_prompt, parse, parse_memo  # noqa: E402
from hejo.protocol import clean_item  # noqa: E402


def post_native(base, model, system, user, image, timeout, max_tokens, think=False):
    msgs = [{"role": "system", "content": system},
            {"role": "user", "content": [cc._image_part(image), {"type": "text", "text": user}]}]
    body = {"model": model, "messages": msgs, "temperature": 0.0, "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": think}}
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read())
    u = d.get("usage") or {}
    return (d["choices"][0]["message"].get("content") or ""), {"input": u.get("prompt_tokens", 0), "output": u.get("completion_tokens", 0)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:18080/v1")
    ap.add_argument("--model", required=True)
    ap.add_argument("--mode", default="json", choices=["json", "uimate", "fara", "holo"])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--ids", default="")
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--max-tokens", type=int, default=1500)
    ap.add_argument("--think", action="store_true", help="생각 단계 켜기(카드 권장 형식·JSON 둘 다)")
    a = ap.parse_args()
    base = cc.check_base_url(a.base_url)
    if a.think:
        os.environ["HEJO_THINK"] = "1"
    P = json.load(open(HERE / "problems.json"))
    if a.ids:
        want = set(a.ids.split(","))
        P = [p for p in P if p["id"] in want]
    client = cc.OpenAIClient(SYSTEM, SCHEMA, model=a.model, base_url=base, timeout=a.timeout, max_tokens=a.max_tokens) \
        if a.mode == "json" else None
    out_path = pathlib.Path(os.environ.get("RUN_OUT") or HERE / "results") / f"{a.tag}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    rows = []
    with open(out_path, "w") as f:
        for p in P:
            w, h = Image.open(p["frame"]).size
            hist = [Step(items=s["items"], results=s["results"]) for s in p["hist"]]
            t0 = time.monotonic()
            err, raw, memo_text, tokens, valid, items = "", "", "", {}, False, []
            try:
                if a.mode == "json":
                    r = client.ask(build_prompt(p["task"], w, h, hist, ctx={"frames": 1}), [p["frame"]])
                    raw, tokens = r.text, r.tokens
                    data = client.to_pixels(r.data, w, h)
                    valid = data is not None
                    items, _, note = parse(data, w, h)
                    memo_text = parse_memo(data) + " " + note
                elif a.mode == "holo":
                    sys.path.insert(0, str(HERE / "holo"))
                    import holoplanner
                    its, memo_text, raw, tokens = holoplanner.one_shot(base, a.model, p["task"], p["hist"], p["frame"], w, h,
                                                                       think=os.environ.get("HOLO_THINK", "1") == "1",
                                                                       max_tokens=a.max_tokens, timeout=a.timeout)
                    valid = bool(its)
                    items = [c for c in (clean_item(i, w, h) for i in its) if c]
                else:
                    system, user = native.build(a.mode, p["task"], p["hist"])
                    raw, tokens = post_native(base, a.model, system, user, p["frame"], a.timeout, a.max_tokens, a.think)
                    its, memo = native.to_items(a.mode, raw, w, h)
                    valid = bool(its)
                    items = [c for c in (clean_item(i, w, h) for i in its) if c]
                    memo_text = memo + " " + raw  # 권장 형식엔 메모 칸이 없다: 답 글 전체로 본다(느슨함)
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"[:300]
            ms = int((time.monotonic() - t0) * 1000)
            g = grade(p, items, memo_text, valid)
            row = {"id": p["id"], "cat": p["cat"], "src": p["src"], "ms": ms, "tokens": tokens, "err": err,
                   "items": items, "raw": raw[:3000], **g}
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(f"{p['id']} {p['cat']:6} {'OK ' if g['ok'] else 'BAD'} {ms:6}ms fmt={int(g['fmt_ok'])} "
                  f"memo={g['memo_ok']} ff={int(g['false_finish'])} {g['why'][:90]} {err[:80]}", flush=True)
    n = len(rows)
    ok = sum(r["ok"] for r in rows)
    print(f"== {a.tag}: {ok}/{n} ok, fmt {sum(r['fmt_ok'] for r in rows)}/{n}, "
          f"avg {sum(r['ms'] for r in rows) / max(n, 1) / 1000:.1f}s")


if __name__ == "__main__":
    main()
