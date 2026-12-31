"""화면 없이 모델 호출만 잰다: 같은 그림·같은 지시로 exec 와 app-server 를 번갈아 부른다.

사용: brain/.venv/bin/python bench/tools/backend_bench.py --n 10 --out <결과.jsonl> \
        --case "<지시>" <그림.jpg> [--case "<지시>" <그림.jpg> ...] [--backends exec,app-server,app-same]
- app-server: 호출마다 새 thread(브레인과 같음). app-same: 한 thread 에 이어 묻는다(앞 그림이 쌓이는지 보기).
- 카톡 그림은 쓰지 않는다. 계산기·빈 TextEdit 같은 시험 그림만 준다.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "brain" / "src"))

from hejo import planner as P  # noqa: E402
from hejo.codex_client import AppServerClient, ExecClient  # noqa: E402


def size(path: str) -> tuple[int, int]:
    from PIL import Image
    with Image.open(path) as im:
        return im.size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--out", required=True)
    ap.add_argument("--backends", default="exec,app-server")
    ap.add_argument("--case", nargs=2, action="append", metavar=("TEXT", "IMAGE"), required=True)
    a = ap.parse_args()
    out = open(a.out, "a", encoding="utf-8")
    clients = {}
    t0 = time.monotonic()
    for b in a.backends.split(","):
        if b == "exec":
            clients[b] = ExecClient(P.SYSTEM, P.SCHEMA)
        else:
            c = AppServerClient(P.SYSTEM, P.SCHEMA)
            c.fresh_thread = b == "app-server"
            clients[b] = c
    print(json.dumps({"startup_s": round(time.monotonic() - t0, 2)}), flush=True)
    rows = []
    for i in range(a.n):
        for text, img in a.case:
            w, h = size(img)
            prompt = P.build_prompt(text, w, h, [], ctx={"frames": 1})
            for b, c in clients.items():
                t = time.monotonic()
                try:
                    r = c.ask(prompt, [img])
                    items, labels, note = P.parse(r.data, w, h)
                    row = {"i": i, "backend": b, "case": pathlib.Path(img).name, "ms": r.ms,
                           "wall_ms": int((time.monotonic() - t) * 1000), "tokens": r.tokens,
                           "chars": len(r.text), "ops": [x["op"] for x in items], "items": items}
                except Exception as e:  # noqa: BLE001
                    row = {"i": i, "backend": b, "case": pathlib.Path(img).name, "error": str(e)[:200]}
                rows.append(row)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                print(b, row.get("wall_ms"), row.get("tokens"), row.get("ops"), flush=True)
    for c in clients.values():
        c.close()
    for b in clients:
        ms = [r["wall_ms"] for r in rows if r["backend"] == b and "wall_ms" in r]
        ot = [r["tokens"].get("output", 0) for r in rows if r["backend"] == b and "tokens" in r]
        it = [r["tokens"].get("input", 0) for r in rows if r["backend"] == b and "tokens" in r]
        if ms:
            print(json.dumps({"backend": b, "n": len(ms), "median_ms": statistics.median(ms),
                              "min_ms": min(ms), "max_ms": max(ms), "median_out": statistics.median(ot),
                              "input_first": it[0], "input_last": it[-1]}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
