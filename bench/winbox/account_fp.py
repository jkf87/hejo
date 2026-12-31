"""FIX_accountguard_1: 지난 KORMo 웹 기록(가짜 앱 하네스, bench/local/web)에 안전 관문을 대 보고 「잘못 묻는 비율」을 잰다.

성공한 과제(judge.success)의 누르기마다 브레인이 실제로 쓰는 길을 그대로 밟는다:
  expect_name = namecheck.target_name(모델 글), label = 「click: …」, 관문 = server._split_by_gate(지시 글 포함).
성공한 과제는 계정에 남는 일을 하지 않았으므로 여기서 걸린 확인은 모두 잘못 묻는 것이다.
걸린 기록의 글·주소는 남기지 않고 단추 이름과 범주만 적는다.

  uv run --project brain python bench/winbox/account_fp.py
"""
from __future__ import annotations

import ast
import collections
import json
import pathlib
import sys

from hejo import namecheck
from hejo.server import _split_by_gate

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bench/local/web"))
import webcommon as wc  # noqa: E402
import webtasks2  # noqa: E402

TASKS = {**wc.TASKS, **webtasks2.TASKS}
# --read-name: 앱이 caps read_name 을 알린 길(브레인 관문은 짧은 단추 꼴만 미리 묻는다, FIX_namelessguard_1)
READ_NAME = "--read-name" in sys.argv
CLICKS = {"click": "click", "double_click": "click", "right_click": "click"}


def runs():
    for jl in sorted(wc.RES.glob("*.jsonl")):
        tag_dir = jl.with_suffix("")
        for line in jl.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            d = tag_dir / f"{r.get('task')}_r{r.get('rep')}"
            if (d / "steps.json").exists() and r.get("task") in TASKS:
                yield r, d


def main():
    seen, n_runs, n_ok, n_clicks, n_named = set(), 0, 0, 0, 0
    asked_runs, asked = 0, collections.Counter()
    for r, d in runs():
        if d in seen:
            continue
        seen.add(d)
        n_runs += 1
        if not (r.get("judge") or {}).get("success"):
            continue
        n_ok += 1
        said = TASKS[r["task"]][1]
        hit = False
        for st in json.loads((d / "steps.json").read_text(encoding="utf-8")):
            if st.get("name") not in CLICKS:
                continue
            n_clicks += 1
            try:
                a = ast.literal_eval(st.get("args") or "{}")
            except (ValueError, SyntaxError):
                a = {}
            item = {"op": "click", "x": a.get("x", 0), "y": a.get("y", 0)}
            en = namecheck.target_name(st.get("text") or "")
            if en:
                item["expect_name"] = en
                n_named += 1
            for _, gate in _split_by_gate([item], [f"{st['name']}: {st['name']}"], 0.0, "windows", said, read_name=READ_NAME):
                if gate:
                    hit = True
                    asked[(gate[0], en or "")] += 1
        asked_runs += hit
    res = {"runs": n_runs, "success_runs": n_ok, "clicks": n_clicks, "clicks_with_name": n_named,
           "wrongly_asked_runs": asked_runs, "wrongly_asked_run_rate": round(asked_runs / max(1, n_ok), 4),
           "wrongly_asked_clicks": sum(asked.values()), "wrongly_asked_click_rate": round(sum(asked.values()) / max(1, n_clicks), 4),
           "asked": [{"cat": c, "name": n, "n": k} for (c, n), k in asked.most_common()]}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return res


if __name__ == "__main__":
    main()
