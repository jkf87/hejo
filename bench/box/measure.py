"""TASK_box: sol 에게 실제로 물어 잰다(브레인과 같은 지시문·출력 틀·프롬프트, caps 에 box).

  accuracy  시험 페이지 5장 × 목표 2곳: box 가 목표 글상자를 다 덮는지, 넘친 폭
  reask     OSD_BOX_REPLAY_RUNS에 지정한 두 기록의 말 두 개 × 5번: box 를 냈는지, 코드를 치려 했는지, 호출 수·초
  unrelated 관련 없는 말 5개: box 를 잘못 쓰지 않는지

uv run --project brain python bench/box/measure.py accuracy|reask|unrelated [회수]
결과: bench/box/out/<이름>.json. 기록 프레임은 이 맥 안에서만 읽고 결과에 넣지 않는다.
"""
import json
import os
import pathlib
import sys
import time

from hejo.planner import CodexPlanner
from hejo.protocol import code_url

HERE = pathlib.Path(__file__).parent
OUT = HERE / "out"
CAPS = ("box", "front_title", "path", "send_guard")
FW, FH = 1056, 687
PAD = 5 * FW / 1470          # 앱이 두는 바깥 여백(5pt)을 프레임 px 로
RUNS = pathlib.Path.home() / "hejo/runs"


def plan(p, text, frame, ctx=None):
    t0 = time.time()
    items, labels, note, tokens, ms, memo = p.plan(text, str(frame), FW, FH, [], ctx=ctx or {})
    return items, round(time.time() - t0, 1), tokens


def score(box, truth, pad=PAD):
    bx = [box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad]
    miss = [max(0, bx[0] - truth[0]), max(0, bx[1] - truth[1]), max(0, truth[2] - bx[2]), max(0, truth[3] - bx[3])]
    over = [max(0, truth[0] - box[0]), max(0, truth[1] - box[1]), max(0, box[2] - truth[2]), max(0, box[3] - truth[3])]
    return {"covered": max(miss) <= 0.5, "miss_px": round(max(miss), 1), "over_px": round(max(over), 1),
            "over_sides": [round(v, 1) for v in over], "miss_sides": [round(v, 1) for v in miss]}


def accuracy(n=1):
    truth = json.loads((OUT / "truth.json").read_text())
    p = CodexPlanner(caps=CAPS)
    rows = []
    try:
        for page, d in truth.items():
            for t in d["targets"]:
                for k in range(n):
                    items, secs, tok = plan(p, t["say"], OUT / f"{page}.jpg")
                    boxes = [i for i in items if i["op"] == "box"]
                    row = {"page": page, "kind": d["name"], "id": t["id"], "say": t["say"], "truth": t["box"], "secs": secs,
                           "ops": [i["op"] for i in items], "n_box": len(boxes)}
                    if boxes:
                        b = boxes[0]
                        row["box"] = [b["x"], b["y"], b["x2"], b["y2"]]
                        row.update(score(row["box"], t["box"]))
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    rows.append(row)
    finally:
        p.close()
    (OUT / "accuracy.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


def _first_plan_frame(run):
    ev = [json.loads(l) for l in (RUNS / run / "events.jsonl").read_text().splitlines()]
    pl = next(e for e in ev if e.get("type") == "plan")
    return RUNS / run / "frames" / f"{pl['frame_seq']:05d}.jpg"


def reask(n=5):
    pair = os.getenv("OSD_BOX_REPLAY_RUNS", "").split()
    if len(pair) != 2:
        raise SystemExit("OSD_BOX_REPLAY_RUNS에 실행 번호 두 개를 공백으로 구분해 넣으세요.")
    a, b = pair
    fa, fb = _first_plan_frame(a), _first_plan_frame(b)
    t1 = "페이지에서 중요한 부분의 마크업 해 줘."
    prev = {"text": t1, "ok": True, "ago": 17, "memo": "",
            "answer": "페이지의 핵심 조합 세 곳을 표시했어요: GQA + 슬라이딩 윈도, Mamba-2 + 어텐션 8층, MLA + 희소 어텐션."}
    cases = [("기록1", t1, fa, {}), ("기록2", "아니 실제로 빨간색으로 테두리를 둘러주라고.", fb, {"prev": prev})]
    rows = []
    for name, text, frame, ctx in cases:
        for k in range(n):
            p = CodexPlanner(caps=CAPS)   # 기록처럼 작업마다 새 플래너
            try:
                items, secs, tok = plan(p, text, frame, ctx)
            finally:
                p.close()
            ops = [i["op"] for i in items]
            row = {"case": name, "try": k + 1, "ops": ops, "n_box": ops.count("box"),
                   "code": any(i["op"] == "text" and code_url(i.get("text", "")) for i in items),
                   "typed": any(i["op"] == "text" for i in items), "ink": ops.count("ink"),
                   "one_call": "box" in ops and "stop" in ops, "secs": secs, "out_tokens": tok.get("output")}
            print(json.dumps(row, ensure_ascii=False), flush=True)
            rows.append(row)
    (OUT / "reask.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


UNRELATED = ["계산기 열어서 23 곱하기 7 해 줘", "메모 앱에 장보기 목록 적어 줘: 우유, 달걀, 식빵", "구글에서 오늘 서울 날씨 검색해 줘",
             "이 페이지 맨 아래까지 내려 줘", "이 표에서 정답률이 가장 높은 모델이 뭐야?"]


def unrelated(n=1):
    rows = []
    p = CodexPlanner(caps=CAPS)
    try:
        for text in UNRELATED:
            for k in range(n):
                items, secs, tok = plan(p, text, OUT / "page2.jpg")
                ops = [i["op"] for i in items]
                row = {"say": text, "ops": ops, "box": "box" in ops, "secs": secs}
                print(json.dumps(row, ensure_ascii=False), flush=True)
                rows.append(row)
    finally:
        p.close()
    (OUT / "unrelated.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    what = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else (5 if what == "reask" else 1)
    {"accuracy": accuracy, "reask": reask, "unrelated": unrelated}[what](n)
