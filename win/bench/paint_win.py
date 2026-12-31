"""그림판 한 획 끌기 시험(실제 화면): 「동그라미」와 「안녕」을 시키고, 브레인이 path 끌기를 보냈는지와 끝 화면을 남긴다.
그림판은 이 시험이 연 것만 닫는다(저장하지 않음). 화면 그림은 E:\\openskydive-win\\tmp 에만 둔다(저장소에 넣지 않는다)."""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parity_win as P  # noqa: E402
from hejo import control  # noqa: E402

TASKS = {"circle": "그림판을 열어서 연필로 큰 동그라미를 하나 그려 줘.",
         "hello": "그림판에 연필로 「안녕」이라고 크게 써 줘."}


def main():
    if P.tool("--windows").get("locked"):
        print("잠김: 시작 안 함"); return 3
    if P.running("mspaint"):
        print("그림판이 이미 떠 있어 시작 안 함"); return 4
    if subprocess.run([str(P.APP), "--notice", "20", "해조 그림판 시험: 동그라미와 「안녕」을 그립니다. 손을 떼 주세요"], env=P.ENV).returncode != 0:
        print("알림에서 멈춤"); return 5
    order = Path(r"E:\openskydive-win\tmp\paint_hidden.txt")
    print("창 내림", P.tool("--tidy", "hide", str(order)))
    rows = []
    try:
        for name, text in TASKS.items():
            t0 = time.time()
            fin = control.run(text, timeout=300)
            secs = time.time() - t0
            drags = [i for i in P.acted(fin.get("task_id") or "") if i.get("op") == "drag"]
            paths = [len(i["path"]) for i in drags if i.get("path")]
            shot = rf"E:\openskydive-win\tmp\paint_{name}.jpg"
            P.tool("--shot", shot)
            row = {"task": name, "secs": round(secs, 1), "ok": bool(fin.get("ok")), "answer": fin.get("answer"),
                   "error": fin.get("error"), "drags": len(drags), "path_points": paths}
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        P.ps("Get-Process mspaint -EA 0 | Stop-Process -Force")   # 이 시험이 연 그림판(저장 안 함)
        print("창 되돌림", P.tool("--tidy", "show", str(order)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
