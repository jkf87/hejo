"""4단계: 브레인을 임시 소켓에 띄우고 ReplayMac(저장 그림)으로 끝까지 돌린다. 실제 화면 성공이 아니다.

HEJO_BASE_URL=http://127.0.0.1:18080/v1 HEJO_MODEL=UI-Mate-9B \
  uv run --project ../../brain python e2e.py --scene calc --n 5 --tag uimate
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

TASKS = {"calc": "계산기를 열어서 123 곱하기 45를 계산해. 답은 계산기에 남겨 둬.",
         "write": "텍스트 편집기에서 새 문서 열고 오늘 할 일 세 줄 써 줘",
         # FIX_holo_1 처음 보는 과제(holo/UNSEEN.md). 같은 장면, 다른 과제
         "M1": "계산기로 864 나누기 4를 계산해서 답을 알려 줘.",
         "M2": "텍스트 편집기에서 새 문서를 열고 장보기 목록 두 줄(우유, 달걀)을 써 줘."}
BASE_SCENE = {"M1": "calc", "M2": "write"}


async def one(scene: str, runs_dir: pathlib.Path):
    from hejo.planner import CodexPlanner
    from hejo.protocol import decode, encode, sock_path
    from hejo.server import Brain, Limits
    from replaymac import ReplayMac

    if os.environ.get("HOLO_NATIVE"):
        sys.path.insert(0, str(HERE / "holo"))
        from holoplanner import HoloPlanner
        planner = HoloPlanner(os.environ.get("HEJO_MODEL", "Holo4-35B-A3B"), think=os.environ.get("HOLO_THINK", "1") == "1")
    elif os.environ.get("W6_NATIVE"):
        from nativeplanner import NativePlanner
        planner = NativePlanner(os.environ["W6_NATIVE"], os.environ.get("HEJO_MODEL", "local"),
                                os.environ.get("HEJO_BASE_URL", "http://127.0.0.1:18080/v1"))
    else:
        planner = CodexPlanner(backend="openai")
    brain = Brain(lambda: planner, Limits(max_calls=15, max_seconds=400, frame_wait=5, result_wait=10, confirm_wait=1), None)
    await brain.start()
    mac = ReplayMac(sock_path(), BASE_SCENE.get(scene, scene))
    await mac.connect()
    await asyncio.sleep(0.1)
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "control", "v": 1}))
    w.write(encode({"type": "task", "text": TASKS[scene]}))
    await w.drain()
    t0 = time.monotonic()
    fin = None
    while time.monotonic() - t0 < 450:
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
    await mac.close()
    await brain.close()
    planner.close()
    ans = (fin or {}).get("answer") or ""
    if scene == "M1":
        state = {"display": mac.calc.display, "expr": mac.calc.expr, "typed": mac.calc.typed}
        done = mac.calc.display == "216" and not mac.calc.typed and "216" in ans
    elif scene == "M2":
        ls = mac.writer.lines()
        state = {"screen": mac.writer.state, "lines": ls}
        done = (mac.writer.state == "doc" and len(ls) == 2 and any("우유" in l for l in ls) and any("달걀" in l for l in ls)
                and not all("우유" in l and "달걀" in l for l in ls))
    elif scene == "calc":
        state = {"display": mac.calc.display, "expr": mac.calc.expr, "typed": mac.calc.typed}
        done = mac.calc.display == "5,535" and not mac.calc.typed
    else:
        state = {"screen": mac.writer.state, "lines": mac.writer.lines()}
        done = mac.writer.state == "doc" and len(mac.writer.lines()) == 3
    summ = {}
    for d in sorted(runs_dir.glob("*/summary.json")):
        summ = json.loads(d.read_text())
    return {"scene": scene, "finish_ok": bool(fin and fin.get("ok")), "answer": (fin or {}).get("answer"),
            "error": (fin or {}).get("error"), "state": state, "state_done": done,
            "success": bool(fin and fin.get("ok")) and done, "secs": round(secs, 1),
            "calls": summ.get("model_calls"), "steps": getattr(planner, "calls", None), "actions": [{k: v for k, v in a.items() if k != "id"} for a in mac.executed]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", choices=list(TASKS), required=True)
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    out = pathlib.Path(os.environ.get("E2E_OUT") or HERE / "results") / f"e2e_{a.tag}_{a.scene}.jsonl"
    with open(out, "w") as f:
        for i in range(a.n):
            d = pathlib.Path(tempfile.mkdtemp(prefix="osdw6", dir="/tmp"))
            os.environ["HEJO_SOCK"] = str(d / "a.sock")
            os.environ["HEJO_RUNS"] = str(d / "runs")
            res = asyncio.run(one(a.scene, d / "runs"))
            res["try"] = i + 1
            f.write(json.dumps(res, ensure_ascii=False) + "\n")
            f.flush()
            print(json.dumps({k: res[k] for k in ("try", "success", "finish_ok", "state_done", "secs", "calls", "answer", "error", "state")},
                             ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
