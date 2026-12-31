"""launch/parity.sh 연습 모드(DRY=1) 흐름 시험. 화면·창·앱을 건드리지 않는다. 가짜 기록 폴더만 쓴다."""
import json, os, pathlib, subprocess, sys, tempfile
from PIL import Image
R = pathlib.Path(__file__).resolve().parents[2]
if not all((R / f).is_file() for f in ("launch/parity.sh", "launch/parity_report.py")):
    reason = "공개본에서 제외한 측정 도구나 화면 자료가 없습니다."
    if __name__ == "__main__":
        print("SKIP", reason)
        sys.exit(0)
    import pytest
    pytest.skip(reason, allow_module_level=True)


def expect(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c: sys.exit(1)


def fake_trace(d):
    d.mkdir(parents=True); (d / "tasks.tsv").write_text("00_calc\t계산기 곱하기\n07_finder\t유틸리티 세기\n10_missing\t없는 앱 열기\n03_drag\t창 끌기\n", encoding="utf-8")
    for name in ("00_calc", "07_finder", "10_missing", "03_drag"):
        for rnd in "ab":
            r = d / "runs" / f"{name}_{rnd}"; r.mkdir(parents=True)
            json.dump({"total_s": 5.0, "n_actions": 7, "actions": [{"type": "click", "ready": 100.0, "end": 100.1}, {"type": "stop", "ready": 101.0}]}, open(r / "trajectory.json", "w"))
            if not name.startswith(("07_", "10_")):   # 07·10 화면은 만들지 않는다: 열려고 하면 보드에 그림이 들어간다
                (r / "shots").mkdir()
                for t, c in ((99.0, "white"), (101.0, "red")):
                    for dd in ("d1", "d2"):
                        Image.new("RGB", (64, 40), c).save(r / "shots" / f"{t:.6f}.{dd}.jpg")


def go(env_extra, args=()):
    d = pathlib.Path(tempfile.mkdtemp(prefix="osdpar"))
    fake_trace(d / "trace")
    env = dict(os.environ, DRY="1", TRACE=str(d / "trace"), OUT=str(d / "out"), HEJO_RUNS=str(d / "runs"), **{"FAKE_RUNNING": "", **env_extra})
    p = subprocess.run(["zsh", str(R / "launch/parity.sh"), *args], env=env, capture_output=True, text=True, timeout=120)
    return p, d


p, d = go({})
expect(p.returncode == 0, f"연습 모드 끝 rc={p.returncode} {p.stderr[-300:]}")
rows = [l.split("\t") for l in (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()]
expect([r[0] for r in rows] == ["00_calc", "07_finder", "03_drag"], f"10_missing 만 빼고 같은 순서 ({[r[0] for r in rows]})")
table = (d / "out/table.md").read_text(encoding="utf-8")
trows = [l for l in table.splitlines() if l.startswith("| ") and not l.startswith("| 과제")]
expect(len(trows) == 3 and "| 00_calc | 1 | 1/1 |" in table and "5.0·7" in table and "앱이 말한 결과" in table, "표: 바퀴·앱이 말한 결과·중앙값 + Skydive 두 바퀴")
expect((d / "out/board.jpg").exists() and Image.open(d / "out/board.jpg").size == (1800, 380 * 3), "끝 화면 보드 한 장(우리·a·b × 3줄)")
log = (d / "out/log.txt").read_text(encoding="utf-8")
expect("[DRY] swift" in log and "[DRY] caffeinate -disu" in log and "tidy hide" in log, "연습 모드: 창 숨기기·포인터·caffeinate 는 실행하지 않고 적기만")

p, d = go({"FAKE_STOP_AT": "2"})
rows = (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()
expect(p.returncode == 0 and len(rows) == 2 and "사용자가 멈춤" in p.stdout, "사용자가 멈추면 뒤는 모두 안 함")

p, d = go({"FAKE_RUNNING": "Safari,Font Book"})
expect(p.returncode == 4 and not (d / "out/runs.tsv").exists(), "Safari·Font Book 이 떠 있으면 시작 안 함")

p, d = go({"FAKE_LOCKED": "locked"})
expect(p.returncode == 3, "잠겨 있으면 시작 안 함")
# FIX_W7_1: 과제 사이에 앱이 답하지 않으면 전부 멈춤
p, d = go({"FAKE_PING_FAIL_AT": "2"})
rows = (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()
expect(p.returncode == 5 and len(rows) == 1 and "전부 멈춤" in p.stdout and (d / "out/table.md").exists(), f"앱 응답 없음 → 뒤는 모두 안 함, 표는 남김 (rc={p.returncode}, {len(rows)}줄)")
# 이름을 주면 그 과제만, 05 만 주면 04 를 앞에 붙임
def fake_trace(d):
    d.mkdir(parents=True); (d / "tasks.tsv").write_text("00_calc\t계산기\n04_menu\t메뉴\n05_continue\t이어서\n06_findlist\t찾기\n", encoding="utf-8")
    for name in ("00_calc", "04_menu", "05_continue", "06_findlist"):
        for rnd in "ab":
            r = d / "runs" / f"{name}_{rnd}"; r.mkdir(parents=True)
            json.dump({"total_s": 5.0, "n_actions": 7, "actions": []}, open(r / "trajectory.json", "w"))
p, d = go({}, ["06_findlist"])
rows = [l.split("\t")[0] for l in (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()]
expect(p.returncode == 0 and rows == ["06_findlist"], f"이름 준 과제만 ({rows}) {p.stdout[-200:]}")
p, d = go({}, ["05_continue"])
rows = [l.split("\t")[0] for l in (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()]
expect(rows == ["04_menu", "05_continue"], f"05 만 주면 04 와 함께 ({rows})")
p, d = go({}, ["99_none"])
expect(p.returncode == 2, "없는 과제 이름이면 시작 안 함")
# FIX_W7_2: --k 3 → 과제 전체 3바퀴, 과제별 n/3
p, d = go({}, ["--k", "3", "00_calc", "06_findlist"])
rows = [l.split("\t") for l in (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()]
table = (d / "out/table.md").read_text(encoding="utf-8")
expect(p.returncode == 0 and [(r[0], r[4]) for r in rows] == [("00_calc", "1"), ("06_findlist", "1"), ("00_calc", "2"), ("06_findlist", "2"), ("00_calc", "3"), ("06_findlist", "3")],
       f"--k 3: 과제 전체를 바퀴 순서대로 ({[(r[0], r[4]) for r in rows]})")
expect("| 00_calc | 3 | 3/3 |" in table and "시작 상태가 다르다" in table, "표: 과제별 성공 3/3, 바퀴마다 시작 상태가 다르다는 줄")
p, d = go({"FAKE_STOP_AT": "3"}, ["--k", "3", "00_calc", "06_findlist"])
rows = (d / "out/runs.tsv").read_text(encoding="utf-8").splitlines()
table = (d / "out/table.md").read_text(encoding="utf-8")
expect(len(rows) == 3 and "| 00_calc | 2 | 1/2 |" in table, f"바퀴 도중 사용자가 멈추면 뒤 바퀴도 안 함, 실패는 n/k 에 셈 ({len(rows)}줄)")
p, d = go({}, ["--k", "0"])
expect(p.returncode == 2, "--k 0 은 거절")

# FIX_W7_2: 이름표 자리(ink_placed)를 우리 끝 화면 위에 점선 상자로
d = pathlib.Path(tempfile.mkdtemp(prefix="osdlab"))
fake_trace(d / "trace")
run_dir = d / "runs" / "t1"; (run_dir / "frames").mkdir(parents=True); (d / "out").mkdir()
Image.new("RGB", (1056, 660), "white").save(run_dir / "frames" / "00001.jpg")
json.dump({"task_id": "t1", "t_start": 0, "t_end": 9, "ok": True, "actions": 2, "model_calls": 1}, open(run_dir / "summary.json", "w"))
(run_dir / "events.jsonl").write_text(json.dumps({"type": "ink_placed", "text": "가\n나", "style": "label", "rect": [756.0, 472.5, 302.4, 189.0],
                                                  "display": 1, "display_rect": [0.0, 0.0, 1512.0, 945.0], "window": None}) + "\n")
(d / "out/runs.tsv").write_text("00_calc\tt1\t0\t9\t1\n")
q = subprocess.run([sys.executable, str(R / "launch/parity_report.py"), str(d / "out"), str(d / "runs"), str(d / "trace")], capture_output=True, text=True)
B = Image.open(d / "out/board.jpg").convert("RGB"); B.crop((0, 0, 600, 380)).save(os.environ.get("LABEL_TILE", "/dev/null"), "PNG") if os.environ.get("LABEL_TILE") else None
# 프레임 1056x660 → 칸 600x(380-26) 로 줄어든다. 상자 왼쪽 위 = 프레임 (528,330) → 칸 비율 600/1056
k = min(600 / 1056, (380 - 26) / 660)
px = B.getpixel((int(528 * k) + 2, 26 + int(330 * k)))
expect(q.returncode == 0 and px[0] - px[1] > 80, f"이름표 자리를 점선 상자로 그림 (점 색 {px})")
print("ALL PASS")
