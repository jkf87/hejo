"""결과 jsonl 들 → 모델별 표(마크다운). python3 summ.py results/*.jsonl"""
import json, sys, pathlib, statistics as st
B = json.load(open(pathlib.Path(__file__).parent / "results/baseline_gpt-6.2-sol.json"))
REC = {b["id"] for b in B}
def pct(a, b): return f"{a}/{b}" if b else "-"
def row(tag, rows, secs="", vram=""):
    c = lambda cat: [r for r in rows if r["cat"] == cat]
    m = [r for r in rows if r.get("memo_ok") is not None]
    rec = [r for r in rows if r["id"] in REC]
    ff = sum(r["false_finish"] for r in rows)
    return (f"| {tag} | {pct(sum(r['ok'] for r in rows), len(rows))} | {pct(sum(r['ok'] for r in rec), len(rec))} | "
            f"{pct(sum(r['ok'] for r in c('coord')), len(c('coord')))} | {pct(sum(r['ok'] for r in c('plan')), len(c('plan')))} | "
            f"{pct(sum(r['ok'] for r in c('finish')), len(c('finish')))} | {ff} | {pct(sum(r['memo_ok'] for r in m), len(m))} | "
            f"{pct(sum(r['fmt_ok'] for r in rows), len(rows))} | {secs} | {vram} |")
print("| 모델·형식 | 전체 | 기록 19 | 좌표 | 계획 | 끝내기 | 거짓 끝냄 | 메모 | 형식 | 초(중앙/최대) | VRAM MiB |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
print(row("gpt-6.2-sol (기록)", [dict(b, cat=b.get("cat") or "", ) for b in B]).replace("| - |", "| - |"))
for f in sys.argv[1:]:
    rows = [json.loads(l) for l in open(f)]
    ms = [r["ms"] / 1000 for r in rows]
    v = pathlib.Path(f).with_suffix(".vram")
    vram = v.read_text().strip() if v.exists() else ""
    print(row(pathlib.Path(f).stem, rows, f"{st.median(ms):.1f}/{max(ms):.1f}", vram))
