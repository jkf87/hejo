"""저장된 프레임 + 가짜 브레인으로만 시험한다(실제 화면·모델·권한 창 없음, 떠 있는 serve에 접속하지 않음)."""
import json, shutil, socket, sys, tempfile, threading, pathlib, time, types
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
if not all((B / f).is_file() for f in ("export.py", "tests/fixtures/run_b75f/frames/00024.jpg", "tests/fixtures/run_e339/frames/00073.jpg")):
    reason = "공개본에서 제외한 측정 도구나 화면 자료가 없습니다."
    if __name__ == "__main__":
        print("SKIP", reason)
        sys.exit(0)
    import pytest
    pytest.skip(reason, allow_module_level=True)
import judge, passk, export
FIX = B / "tests/fixtures/run_b75f"
def expect(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c: sys.exit(1)

d = pathlib.Path(tempfile.mkdtemp()); sock = d / "a.sock"
passk.RUNS = d; judge.RUNS = d; export.RUNS = d; passk.SOCK = sock
args = types.SimpleNamespace(timeout=5, k=3, text_only=True)
judge.screen_state = lambda: "unlocked"                   # 이 맥이 잠겨 있어도 시험은 풀린 것으로 본다(잠김 시험은 test_lock.py)
judge.ax_available = lambda: False                       # 손쉬운 사용 안 되는 맥
judge.read_calc_display = lambda: (None, judge.AX_DENIED)
_real_sh = judge.sh
judge.sh = lambda *a, **k: _real_sh(*a, **k) if str(a[0]).endswith("/ocr") else types.SimpleNamespace(returncode=0, stdout="", stderr="")   # OCR만 진짜, open/osascript/pgrep은 안 돌림
judge.time.sleep = lambda s: None
judge.running = lambda n: False; judge.quit_app = lambda n, wait=8.0: True   # 앱 종료 대기 루프가 8초씩 도는 것을 막는다
import calcread
real_read = calcread.read_calc
def fake_read(img):           # 고정 프레임(00024·00073)은 진짜 읽기, 나머지는 파일 이름이 가리키는 값(shot_?.jpg = 못 읽음)
    img = pathlib.Path(img)
    if img.name in ("00024.jpg", "00073.jpg"): return real_read(img)
    v = img.stem.split("_")[1]
    digs = [c for c in v if c.isdigit()]   # 초기화 확인(reset_check)이 보는 글자 덩어리 정보도 흉내 낸다
    det = {} if v == "?" else dict(blobs=len(digs), small=v.count(","), blob_digits=[(c, 0.2) for c in digs])
    return dict(value=None if v == "?" else v, status="unknown" if v == "?" else "ok", reason="가짜: 못 읽음" if v == "?" else "", detail=det)
calcread.read_calc = fake_read

served = []    # 가짜 브레인이 받은 지시
script = []    # 지시마다 돌려줄 행동: ("fixture"|"typed:<표시값>"|"reset:<표시값>"|"stopped")
def new_run(tid, text, items, shot):
    r = d / tid; (r / "frames").mkdir(parents=True)
    ev = [{"type": "actions", "items": items}]
    t = 100.0
    for it in items:
        ev.append({"type": "result", "id": it["id"], "ok": True, "t_start": t, "t_end": t + .1}); t += .2
    if shot:
        (r / "frames" / shot).write_bytes(b"x"); ev.append({"type": "frame", "jpeg_path": f"frames/{shot}", "t": t})
    (r / "events.jsonl").write_text("\n".join(json.dumps(e) for e in ev))
    (r / "summary.json").write_text(json.dumps({"task_id": tid, "text": text, "t_start": 100.0, "t_end": t, "answer": "5,535", "actions": len(items), "model_calls": 2, "tokens": 900, "stt_ms": 0}))
def handle(task):
    n = len(served); served.append(task["text"]); tid = f"r{n}"; act = script.pop(0)
    if act in ("fixture", "fixture_e339"):   # 근거 실행(b75f: 열기만 하고 읽음 / e339: 답 5,535, 마지막 화면 225)을 그대로 되살린다
        shutil.copytree(FIX if act == "fixture" else FIX.parent / "run_e339", d / tid); return tid, {"ok": True, "answer": "123 × 45 = 5,535"}
    if act == "stopped": return tid, {"ok": False, "error": "stopped by user"}
    kind, _, val = act.partition(":")
    if kind == "reset": new_run(tid, task["text"], [{"id": "a1", "op": "click", "x": 1, "y": 1}], f"shot_{val}.jpg")
    else:
        items = [{"id": "a1", "op": "hotkey", "keys": ["cmd", "space"]}, {"id": "a2", "op": "text", "text": "Calculator"}, {"id": "a3", "op": "press", "key": "enter"},
                 {"id": "a4", "op": "text", "text": "123*45"}, {"id": "a5", "op": "press", "key": "enter"}] if kind == "typed" else [{"id": "a1", "op": "inspect"}]
        new_run(tid, task["text"], items, f"shot_{val}.jpg")
    return tid, {"ok": True, "answer": "5,535"}
def serve():
    s = socket.socket(socket.AF_UNIX); s.bind(str(sock)); s.listen(5)
    while True:
        c, _ = s.accept(); f = c.makefile("rw", encoding="utf-8")
        assert json.loads(f.readline())["role"] == "control"; task = json.loads(f.readline())
        tid, fin = handle(task)
        f.write(json.dumps({"type": "accepted", "task_id": tid, "text": task["text"]}) + "\n")
        f.write(json.dumps({"type": "finish", "task_id": tid, **fin}) + "\n"); f.flush(); c.close()
threading.Thread(target=serve, daemon=True).start(); time.sleep(0.3)

# 1) 회귀: 계산기에 남은 5,535를 읽기만 한 실행(b75f). 표시값은 5535로 읽히지만 반드시 실패
ev = judge.load_events("x", FIX.parent) if False else [json.loads(l) for l in (FIX / "events.jsonl").read_text().splitlines()]
expect(judge.entered_numbers(ev)[0] is False, "b75f: 계산기가 뜬 뒤 숫자 입력 동작 0개")
disp, why = judge.read_display_ocr("run_b75f", FIX.parent)
expect(judge.norm_number(disp) == 5535, f"b75f: 마지막 프레임 진짜 OCR이 5535를 읽음 ({disp})")
expect(judge.judge_calc(disp, entered=False)[0] is False, "b75f: 표시값 5535여도 입력 동작이 없으면 실패")
script[:] = ["reset:0", "fixture"]
r = passk.one_run("calc", 0, False, args)
expect(r["ok"] is False and "숫자를 넣은 동작이 없음" in r["judge"] and r["read_by"].startswith("OCR") and r["reset_by"] == "브레인 AC + OCR", "b75f 전체 경로: 실패, 읽은 방법 OCR, 초기화는 브레인 AC")
expect(served[0].startswith("계산기에서 AC를 눌러 0으로"), "초기화 지시문이 브레인으로 감")
# 1b) 회귀 e339: 답은 5,535, 숫자도 넣었지만 마지막 화면은 225 → 실패(판정은 답이 아니라 마지막 화면)
script[:] = ["reset:0", "fixture_e339"]
r = passk.one_run("calc", 0, False, args)
expect(r["answer"] == "123 × 45 = 5,535" and r["entered"] is True and r["read_value"] == "225", "e339: 답 5,535, 입력 동작 있음, 마지막 화면 225")
expect(r["ok"] is False and "225" in r["judge"], "e339: 답이 맞아도 마지막 화면 225 → 실패")
expect(r["frame_lag_s"] and r["frame_lag_s"] > 7 and "finish보다" in r["frame_note"] and "앞섬" in r["judge"], f"e339: 마지막 프레임이 finish보다 {r['frame_lag_s']}초 앞선다고 결과에 적힘")
# 2) 정상: 숫자를 넣고 5,535
script[:] = ["reset:0", "typed:5,535"]
r = passk.one_run("calc", 1, False, args); expect(r["ok"] and r["entered"] and r["read_value"] == "5,535", "숫자 입력 + 5,535 → 성공")
# 2b) 숫자는 넣었는데 마지막 화면을 못 읽음 → 판정 불가(성공도 실패도 아님), 통계에서 판정 수에 안 들어감
script[:] = ["reset:0", "typed:?"]
r = passk.one_run("calc", 1, False, args)
expect(r.get("undetermined") and r["ok"] is False and r["fail"].startswith("판정 불가"), "숫자 입력 + 못 읽음 → 판정 불가")
st_u = passk.pass_stats([True, True, True, True], 5); expect(st_u["pass_hat_k"] == 0, "판정 불가 1회가 있으면(4회만 판정) Pass^5 = 0")
md_u = passk.table({"tasks": {"calc": {"input_mode": "글 입력", "stats": st_u, "undetermined": 1, "runs": [r]}}}); expect("판정 불가" in md_u, "표에 「판정 불가」")
# 3) 입력은 했는데 결과가 틀림
script[:] = ["reset:0", "typed:5,534"]
r = passk.one_run("calc", 2, False, args); expect(not r["ok"] and "5534" in r["judge"], "숫자 입력 + 5,534 → 실패")
# 4) 초기화가 0이 아니면 그 회차는 안 돌린다(측정 지시가 가지 않음)
before = len(served); script[:] = ["reset:5,535", "typed:5,535"]
r = passk.one_run("calc", 3, False, args)
expect(r.get("not_run") and "0 하나여야 함" in r["fail"] and len(served) == before + 1 and script == ["typed:5,535"], "초기화 뒤 5,535 → 안 돌림, 까닭 기록")
# 5) 사용자가 Esc 두 번 → 남은 회차 안 돌림, Pass^k = 0
script[:] = ["reset:0", "typed:5,535", "reset:0", "stopped", "reset:0", "typed:5,535"]
runs, stopped = passk.run_set("calc", types.SimpleNamespace(timeout=5, k=5, text_only=True))
expect(stopped and len(runs) == 2 and runs[1]["user_stopped"] and script == ["reset:0", "typed:5,535"], "2회차에서 멈춤 → 3~5회차 안 돌림")
st = passk.pass_stats([r["ok"] for r in runs if not r.get("not_run")], 5)
expect(st["pass_hat_k"] == 0 and st["ran"] == 1 and st["k"] == 5, "멈춘 뒤 Pass^5 = 0 (1회만 돎)")
# 6) 통계 모양
expect(passk.pass_stats([True] * 5)["pass_hat_k"] == 1 and passk.pass_stats([True] * 4, 5)["pass_hat_k"] == 0, "Pass^k는 k회를 다 돌아야 1")
# 7) 표에 안 돌림 표시
md = passk.table({"tasks": {"calc": {"input_mode": "글 입력", "stats": st, "runs": runs}}}); expect("안 돌림" in md and "(OCR" in md, "표에 안 돌림·읽은 방법")
# 8) 브레인이 없을 때 죽지 않는다
passk.SOCK = d / "none.sock"; script[:] = []
r = passk.one_run("calc", 0, False, args); expect(not r["ok"] and r.get("not_run"), "브레인 없음 → 안 돌림")
print("PASS")
