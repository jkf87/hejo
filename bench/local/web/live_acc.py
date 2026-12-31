"""TASK_kormolive 2단계: 나(그림 먼저)의 정확도 싼 시험. 서버만(브라우저 없음), 틀을 펼친 /completion 으로 보낸다.

python live_acc.py ground [--forms ga,na1,na2]   # 누를 자리 19개(ground/targets.json): 상자 안을 눌렀나
python live_acc.py first                         # 저장된 화면 18장: 첫 동작이 가와 같은가(가끼리 두 번 = 흔들림 기준)
"""
from __future__ import annotations

import base64
import http.client
import json
import pathlib
import sys
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import kormo_run as kr  # noqa: E402
import live_bench as lb  # noqa: E402
import webcommon as wc  # noqa: E402

OUT = wc.RES / "live"


def ask(form, task, url, png):
    b = lb.body(lb.first_user(form, task, url, png), stream=False)
    c = http.client.HTTPConnection(lb.HOST, lb.PORT, timeout=300)
    c.request("POST", "/completion", json.dumps(b), {"Content-Type": "application/json"})
    d = json.loads(c.getresponse().read())
    text = d.get("content", "")
    try:
        name, a = kr.parse_call(text)
    except ValueError as e:
        name, a = "PARSE", {"err": str(e)}
    tm = d.get("timings") or {}
    return name, a, {"prompt_n": tm.get("prompt_n"), "predicted_n": tm.get("predicted_n")}


def ground(forms):
    D = wc.RES / "ground"
    T = json.loads((D / "targets.json").read_text())
    res = []
    for t in T:
        png = (D / t["img"]).read_bytes()
        task = f"화면에 보이는 '{t['name']}' 메뉴(링크)를 눌러 줘."
        for f in forms:
            name, a, tm = ask(f, task, t["url"], lb.perturb(png))
            bx, ok = t["box"], False
            if name in ("click", "double_click"):
                x, y = a["x"] / 1000 * wc.W, a["y"] / 1000 * wc.H
                ok = bx["x"] - 4 <= x <= bx["x"] + bx["width"] + 4 and bx["y"] - 4 <= y <= bx["y"] + bx["height"] + 4
            res.append({"name": t["name"], "form": f, "act": name, "args": a, "ok": ok, **tm})
            print(f, t["name"], name, a, ok, flush=True)
    (OUT / "ground.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for f in forms:
        print(f, "hits", sum(r["ok"] for r in res if r["form"] == f), "/", len(T))


def screens():
    """과제마다 첫 화면(8) + 최종 측정 r1 의 중간 화면 s02·s04(10). 중간 화면도 「첫 메시지」 꼴로 묻는다."""
    tasks = {**wc.TASKS}
    import webtasks2
    tasks.update(webtasks2.TASKS)
    out = []
    for tid in ("T1", "T2", "T3", "T4", "T5"):
        d = wc.RES / "kormo_C_settle" / f"{tid}_r1"
        steps = json.loads((d / "steps.json").read_text())
        for k in (0, 2, 4):
            if (d / f"s{k:02d}.png").exists():
                url = tasks[tid][0] if k == 0 else (steps[k].get("url") if k < len(steps) else None)
                if url:
                    out.append((f"{tid}_s{k}", tasks[tid][1], wc.dec(url), (d / f"s{k:02d}.png").read_bytes()))
    for tid in ("N1", "N2", "N3"):
        d = wc.RES / "kormo_final_new" / f"{tid}_r1"
        out.append((f"{tid}_s0", tasks[tid][1], tasks[tid][0], (d / "s00.png").read_bytes()))
    return out


def same(a, b):
    (n1, x), (n2, y) = a, b
    if n1 != n2:
        return False
    if n1 in ("click", "double_click", "right_click", "hover", "focus"):
        return abs(x["x"] - y["x"]) <= 30 and abs(x["y"] - y["y"]) <= 30
    if n1 == "type":
        return x["text"].strip() == y["text"].strip()
    if n1 == "goto":
        p, q = urllib.parse.urlparse(x["url"]), urllib.parse.urlparse(y["url"])
        return (p.netloc, p.path.rstrip("/")) == (q.netloc, q.path.rstrip("/"))
    if n1 == "scroll":
        return (x.get("scroll_dy", 0) > 0) == (y.get("scroll_dy", 0) > 0)
    return True


def first():
    res = []
    for sid, task, url, png in screens():
        row = {"id": sid}
        for f in ("ga", "ga2", "na1", "na2"):
            name, a, tm = ask(f.rstrip("2") if f == "ga2" else f, task, url, lb.perturb(png))
            row[f] = [name, a]
        for f in ("ga2", "na1", "na2"):
            row["same_" + f] = same(row["ga"], row[f])
        res.append(row)
        print(json.dumps(row, ensure_ascii=False)[:300], flush=True)
    (OUT / "first.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for f in ("ga2", "na1", "na2"):
        print(f, "same as ga:", sum(r["same_" + f] for r in res), "/", len(res))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "ground":
        ground(sys.argv[3].split(",") if len(sys.argv) > 3 else ["ga", "na1", "na2"])
    else:
        first()
