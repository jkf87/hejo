"""FIX 6: KORMo 자기 궤적(기준 측정 성공분)에서 사이트별 「처음 주소 → 도착 주소」 한 줄. sol 궤적은 쓰지 않는다."""
import json, pathlib, sys, urllib.parse
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import webcommon as wc
R = wc.RES
lines = {}
for f in ("kormo_first.jsonl", "kormo_main.jsonl"):
    for l in open(R / f):
        r = json.loads(l)
        assert r["model"] == "kormo"
        if not r["success"]:
            continue
        start = wc.TASKS[r["task"]][0]
        site = urllib.parse.urlparse(start).netloc
        lines[site] = f"(지난번 이 사이트 일에서 기억한 길: {start} 에서 시작해 {r['final_url']} 에 도착했다.)"
(R / "routes.json").write_text(json.dumps(lines, ensure_ascii=False, indent=1))
print(json.dumps(lines, ensure_ascii=False, indent=1))
