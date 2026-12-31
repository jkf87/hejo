"""jsonl 결과를 표로. python summ_web.py <파일.jsonl> ..."""
import json, statistics, sys
from collections import defaultdict
for f in sys.argv[1:]:
    R = [json.loads(l) for l in open(f)]
    by = defaultdict(list)
    for r in R: by[r["task"]].append(r)
    allk = sum(1 for t, rs in by.items() if all(r["success"] for r in rs))
    secs = [r["secs"] for r in R]; steps = [r["steps"] or 0 for r in R]
    if R[0]["model"] == "kormo":
        dec = [w for r in R for w in r["call_wall_s"]]
        pn = [p for r in R for p in r["prompt_n"][1:] if p is not None]
    else:
        dec = [p for r in R for p in r.get("plan_s", [])]; pn = []
    per_step = sum(secs) / max(sum(steps), 1)
    print(f"## {f}")
    print("과제 | n/k | 거짓 끝냄 | 중앙값 초 | 걸음 중앙값")
    for t in sorted(by):
        rs = by[t]
        print(f"{t} | {sum(r['success'] for r in rs)}/{len(rs)} | {sum(r['false_finish'] for r in rs)} | "
              f"{statistics.median([r['secs'] for r in rs]):.0f} | {statistics.median([r['steps'] or 0 for r in rs])}")
    print(f"모두 성공 과제 {allk}/{len(by)}, 성공 {sum(r['success'] for r in R)}/{len(R)}, 거짓 끝냄 {sum(r['false_finish'] for r in R)}, "
          f"시간 중앙값 {statistics.median(secs):.1f}s, 걸음 합 {sum(steps)}, 걸음당 {per_step:.2f}s, "
          f"판단 한 번 중앙값 {statistics.median(dec) if dec else 0:.2f}s" + (f", 새로 읽은 토큰 중앙값 {statistics.median(pn):.0f}" if pn else ""))
    errs = defaultdict(int)
    for r in R:
        if not r["success"]: errs[(r["task"], r["error"] or ("false_finish" if r["false_finish"] else r["terminal"]))] += 1
    print("실패:", dict(errs)); print()
