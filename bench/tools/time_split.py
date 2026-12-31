"""실행 기록(events.jsonl)에서 걸린 시간을 나눈다: 모델 기다림·동작·화면 잡기·확인 창·나머지.

사용: python3 bench/tools/time_split.py <runs.tsv> [runs 폴더]
- 모델: plan 이벤트 시각 - 그 앞 마지막 이벤트 시각(프레임을 받은 뒤 계획이 나올 때까지)
- 동작: actions 보냄 → 그 묶음의 마지막 result
- 화면: capture 보냄 → 다음 frame 받음
- 확인: confirm 보냄 → confirm_reply 또는 다음 이벤트
"""
import json, pathlib, sys

tsv = pathlib.Path(sys.argv[1])
runs = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else pathlib.Path.home() / "hejo/runs")
print("| 과제 | 전체 초 | 모델 | 동작 | 화면 잡기 | 확인 창 | 나머지 | 모델 호출 | 결과 못 받은 묶음 |\n|---|---|---|---|---|---|---|---|---|")
tot = [0.0] * 6
for line in tsv.read_text(encoding="utf-8").splitlines():
    name, tid = line.split("\t")[:2]
    f = runs / tid / "events.jsonl"
    if not f.exists():
        continue
    ev = [json.loads(l) for l in f.open(encoding="utf-8")]
    t0, t1 = ev[0]["t_log"], ev[-1]["t_log"]
    model = act = cap = conf = 0.0
    calls = noresult = 0
    for i, e in enumerate(ev):
        ty, t = e.get("type"), e["t_log"]
        if ty == "plan" and e.get("dir") == "internal":
            calls += 1
            model += t - ev[i - 1]["t_log"]
        elif ty == "actions" and e.get("dir") == "out":
            ids = {it["id"] for it in e.get("items", [])}
            ends = [x["t_log"] for x in ev[i + 1:] if x.get("type") == "result" and x.get("id") in ids]
            noresult += not ends
            act += (max(ends) if ends else ev[min(i + 1, len(ev) - 1)]["t_log"]) - t
        elif ty == "capture" and e.get("dir") == "out":
            nxt = next((x["t_log"] for x in ev[i + 1:] if x.get("type") == "frame"), None)
            cap += (nxt - t) if nxt else 0
        elif ty == "confirm" and e.get("dir") == "out":
            nxt = next((x["t_log"] for x in ev[i + 1:] if x.get("type") in ("confirm_reply", "finish", "actions", "confirm_close")), t)
            conf += nxt - t

    total = t1 - t0
    rest = total - model - act - cap - conf
    for k, v in enumerate((total, model, act, cap, conf, rest)):
        tot[k] += v
    print(f"| {name} | {total:.1f} | {model:.1f} | {act:.1f} | {cap:.1f} | {conf:.1f} | {rest:.1f} | {calls} | {noresult} |")
pct = lambda v: f"{v:.1f} ({100 * v / tot[0]:.0f}%)" if tot[0] else "-"
print(f"| 합계 | {tot[0]:.1f} | {pct(tot[1])} | {pct(tot[2])} | {pct(tot[3])} | {pct(tot[4])} | {pct(tot[5])} | | |")
