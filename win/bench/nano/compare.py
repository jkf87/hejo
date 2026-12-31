"""nanobench 결과와 Whisper 결과를 같은 30문장·무음 10개로 견준다. 맥에서 돌린다.
  python3 compare.py <nano 결과 jsonl> <meta.json> [Whisper jsonl ...]
틀린 글자: 숫자·영문·한글만 남겨 소문자로 바꾼 뒤 편집 거리. 헛글: 정답이 없는 파일(무음·잡음)에서 글이 나온 수."""
import json, re, statistics, sys
nano_path, meta_path, *wh = sys.argv[1:]
meta = json.load(open(meta_path, encoding="utf-8"))
norm = lambda s: re.sub(r"[^0-9A-Za-z가-힣]", "", s or "").lower()


def ed(a, b):
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        c = [i]
        for j, y in enumerate(b, 1):
            c.append(min(p[j] + 1, c[-1] + 1, p[j - 1] + (x != y)))
        p = c
    return p[-1]


def score(rows, name):
    head = next((r for r in rows if r.get("file") is None or "load_ms" in r and "ms" not in r), {})
    by = {}
    for r in rows:
        f = r.get("file")
        if f and f not in by:
            by[f] = r
    ts, err, tot, ghost, miss, bad = [], 0, 0, 0, 0, []
    for k, m in meta.items():
        r = by.get(k + ".wav")
        if r is None:
            miss += 1; continue
        if m.get("text"):
            ts.append(r["ms"])
            q = ed(norm(m["text"]), norm(r.get("text")))
            err += q; tot += len(norm(m["text"]))
            if q: bad.append((k, m["text"], r.get("text")))
        elif norm(r.get("text")):
            ghost += 1; bad.append((k, "(소리 없음)", r.get("text")))
    mem = max([r.get("peak_ws_mb", 0) for r in rows] + [0]) or None
    return dict(name=name, load_ms=head.get("load_ms"), n=len(ts), median_ms=statistics.median(ts) if ts else None,
                max_ms=max(ts) if ts else None, mem_mb=mem, err=err, tot=tot, ghost=ghost, missing=miss, bad=bad)


rows = [json.loads(l) for l in open(nano_path, encoding="utf-8") if l.strip()]
res = [score(rows, "nano")]
for w in wh:   # 경로[:id 끝말] — 끝말을 주면 그 설정(예 w8-trim-h0)의 줄만 쓴다
    w, _, suf = w.partition(":")
    wr = [json.loads(l) for l in open(w, encoding="utf-8") if l.strip()]
    wr = [r for r in wr if not suf or r.get("id", "").startswith("_load") or r.get("id", "").endswith(suf)]
    for r in wr:
        if r.get("id", "").startswith("_load"):
            r["file"] = None
    res.append(score(wr, "Whisper " + w.split("/")[-1] + (" " + suf if suf else "")))
print("| 엔진 | 올리기 | 중앙값 | 가장 느림 | 메모리 최댓값 | 틀린 글자 | 헛글 | 빠진 파일 |")
print("|---|---|---|---|---|---|---|---|")
for s in res:
    f = lambda v, u="": "-" if v is None else f"{v}{u}"
    print(f"| {s['name']} | {f(s['load_ms'], 'ms')} | {f(s['median_ms'], 'ms')} | {f(s['max_ms'], 'ms')} | {f(s['mem_mb'], 'MB')} | "
          f"{s['err']}/{s['tot']} ({s['n']}문장) | {s['ghost']} | {s['missing']} |")
for s in res:
    print("\n#", s["name"], "틀린 것")
    for b in s["bad"]:
        print("  ", b)
