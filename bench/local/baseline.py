"""기준선: 기록에 있는 gpt-6.2-sol 답(plan 이벤트)을 같은 채점기로 매긴다. 새로 부르지 않는다."""
import json, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from grade import grade
from problems import plans, RUNS
P = json.load(open(pathlib.Path(__file__).parent / "problems.json"))
out = []
for p in P:
    if p["src"] != "rec":
        continue
    pl = plans(p["run"])[p["call"] - 1]
    g = grade(p, pl["items"], pl.get("note", "") + " " + pl.get("memo", ""), True)
    # 걸린 시간: plan 이벤트 시각 - 그 직전 capture 요청 시각(대략). 기록의 t_log 차이로 잰다.
    out.append({"id": p["id"], "items": pl["items"], **g})
    print(p["id"], p["cat"], "OK " if g["ok"] else "BAD", g["why"], "memo:", g["memo_ok"])
json.dump(out, open(pathlib.Path(__file__).parent / "results/baseline_gpt-6.2-sol.json", "w"), ensure_ascii=False, indent=1)
