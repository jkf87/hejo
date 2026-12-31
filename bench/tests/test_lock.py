"""잠긴 화면에서는 재지 않는다. 가짜 브레인(받은 지시를 센다)·가짜 잠김 판정만 쓴다. 실제 화면·키·마우스·잠금 해제 없음."""
import json, os, socket, subprocess, sys, tempfile, threading, pathlib, time, types
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
import judge, passk, calcread
def expect(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c: sys.exit(1)

d = pathlib.Path(tempfile.mkdtemp()); sock = d / "a.sock"; passk.RUNS = d; judge.RUNS = d; passk.SOCK = sock
args = types.SimpleNamespace(task="calc", k=5, timeout=5, countdown=0, text_only=True)
_real_sh = judge.sh
judge.sh = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="", stderr="")
judge.time.sleep = lambda s: None
judge.running = lambda n: False; judge.quit_app = lambda n, wait=8.0: True
judge.ax_available = lambda: False; judge.read_calc_display = lambda: (None, judge.AX_DENIED)
def fake_read(img):                        # 초기화 확인(reset_check)이 보는 글자 덩어리 정보도 흉내 낸다
    v = pathlib.Path(img).stem.split("_")[1]; digs = [c for c in v if c.isdigit()]
    return dict(value=v, status="ok", reason="", detail=dict(blobs=len(digs), small=v.count(","), blob_digits=[(c, 0.2) for c in digs]))
calcread.read_calc = fake_read
served, script = [], []
counter = [0]
def new_run(tid, items, shot):
    r = d / tid; (r / "frames").mkdir(parents=True); (r / "frames" / shot).write_bytes(b"x")
    ev = [{"type": "actions", "items": items}] + [{"type": "result", "id": it["id"], "ok": True, "t_start": 100 + n, "t_end": 100.1 + n} for n, it in enumerate(items)]
    ev.append({"type": "frame", "jpeg_path": f"frames/{shot}", "t": 110.0})
    (r / "events.jsonl").write_text("\n".join(json.dumps(e) for e in ev)); (r / "summary.json").write_text(json.dumps({"task_id": tid, "t_start": 100.0, "t_end": 110.0, "actions": len(items), "model_calls": 1, "tokens": 1}))
def handle(task):
    served.append(task["text"]); counter[0] += 1; tid = f"r{counter[0]}"; act = script.pop(0) if script else "typed:5,535"
    if act == "locked_error": return tid, {"ok": False, "error": "screen locked"}
    kind, _, val = act.partition(":")
    items = [{"id": "a1", "op": "click", "x": 1, "y": 1}] if kind == "reset" else [{"id": "a1", "op": "press", "key": "enter"}, {"id": "a2", "op": "text", "text": "123*45"}]
    new_run(tid, items, f"shot_{val}.jpg"); return tid, {"ok": True, "answer": "5,535"}
def serve():
    s = socket.socket(socket.AF_UNIX); s.bind(str(sock)); s.listen(5)
    while True:
        c, _ = s.accept(); f = c.makefile("rw", encoding="utf-8"); f.readline(); task = json.loads(f.readline()); tid, fin = handle(task)
        f.write(json.dumps({"type": "accepted", "task_id": tid}) + "\n"); f.write(json.dumps({"type": "finish", "task_id": tid, **fin}) + "\n"); f.flush(); c.close()
threading.Thread(target=serve, daemon=True).start(); time.sleep(0.3)
def states(seq, default="locked"):         # screen_state()를 부를 때마다 seq에서 하나씩 꺼낸다(다 쓰면 default)
    it = iter(seq); calls = []
    def f(): v = next(it, default); calls.append(v); return v
    judge.screen_state = f; return calls

# 1) 처음부터 잠김: 브레인에 지시 0개, 회차·남은 일 모두 안 돌림, 재지 않음
served.clear(); script[:] = []; states([], "locked"); args.task = "both"
res = passk.measure(args)
c = res["tasks"]["calc"]; v = res["tasks"]["version"]
expect(len(served) == 0, f"잠김 → 브레인에 보낸 지시 {len(served)}개")
expect(len(c["runs"]) == 1 and c["runs"][0]["not_run"] and "화면 잠김" in c["runs"][0]["fail"] and c["stats"]["ran"] == 0 and c["stats"]["pass_hat_k"] == 0, "잠김 → 1회차 「안 돌림: 화면 잠김」, 나머지 4회차는 시작도 안 함")
expect(v["runs"] == [] and v["skipped"] and "화면 잠김" in v["skipped"] and "화면 잠김" in res["halt"], "잠김 → 남은 일(version)도 안 돌림, halt 기록")
expect("안 돌림" in passk.table(res), "표에 안 돌림")
# 2) 2회차 직전에 잠김: 1회차만 셈
served.clear(); script[:] = ["reset:0", "typed:5,535"]; args.task = "calc"
calls = states(["unlocked"] * 4)          # 1회차의 확인 4번(직전·초기화 뒤·지시 직전·끝난 뒤)이 풀림, 그다음부터 잠김
res = passk.measure(args); c = res["tasks"]["calc"]
expect(len(c["runs"]) == 2 and c["runs"][0]["ok"] and c["runs"][1]["not_run"] and "화면 잠김" in c["runs"][1]["fail"], "2회차 직전에 잠김 → 1회차 성공, 2회차 안 돌림")
expect(c["stats"]["ran"] == 1 and c["stats"]["n_pass"] == 1 and c["stats"]["pass_hat_k"] == 0 and len(served) == 2, f"1회차만 셈(ran=1), Pass^5=0, 브레인 지시 {len(served)}개(1회차의 초기화+측정뿐)")
# 3) 판정 도구 실패(모름) → 재지 않음
served.clear(); states([], "unknown"); res = passk.measure(args)
expect(len(served) == 0 and "모름" in res["tasks"]["calc"]["runs"][0]["fail"] and res["tasks"]["calc"]["runs"][0]["not_run"], "판정 도구가 모름 → 안 돌림(지시 0개)")
# 3b) 진짜 판정 함수: 도구가 실패하거나 이상한 출력이면 unknown
real_run = judge.subprocess.run; real_state = None
import importlib; importlib.reload(judge); judge.sh = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="", stderr="")   # 진짜 screen_state 되살림
def boom(*a, **k): raise OSError("도구 없음")
judge.subprocess.run = boom; expect(judge.screen_state() == "unknown", "도구 실행 실패 → unknown")
judge.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="garbage\n", stderr=""); expect(judge.screen_state() == "unknown", "이상한 출력 → unknown")
judge.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=2, stdout="unlocked\n", stderr=""); expect(judge.screen_state() == "unknown", "끝값 2 → unknown")
judge.subprocess.run = real_run
st = judge.screen_state(); expect(st in ("locked", "unlocked"), f"진짜 도구(이 맥, 읽기만): {st}")
# 이후 시험에서 갈아 끼움 + 위에서 바꾼 judge 패치를 다시 건다
judge.running = lambda n: False; judge.quit_app = lambda n, wait=8.0: True; judge.time.sleep = lambda s: None
judge.ax_available = lambda: False; judge.read_calc_display = lambda: (None, judge.AX_DENIED); judge.RUNS = d
# 4) 브레인이 「screen locked」로 끝냄 → 실패로 세지 않고 멈춤
served.clear(); script[:] = ["reset:0", "locked_error"]; states([], "unlocked")
res = passk.measure(args); c = res["tasks"]["calc"]
expect(len(c["runs"]) == 1 and c["runs"][0]["not_run"] and "도중에 잠김" in c["runs"][0]["fail"] and c["stats"]["ran"] == 0 and not c["runs"][0]["ok"], "finish error=screen locked → 「안 돌림: 도중에 잠김」, 실패로 안 셈, 멈춤")
# 5) 지시를 보내고 끝난 뒤 잠겨 있음(도중에 잠김) → 같음
served.clear(); script[:] = ["reset:0", "typed:5,535"]; states(["unlocked"] * 3, "locked")
res = passk.measure(args); c = res["tasks"]["calc"]
expect(len(c["runs"]) == 1 and "도중에 잠김" in c["runs"][0]["fail"] and c["stats"]["ran"] == 0, "지시 뒤 화면이 잠김 → 도중에 잠김, 성공·실패로 안 셈")
# 6) 초기화 직후 잠김 → 측정 지시는 안 보냄
served.clear(); script[:] = ["reset:0"]; states(["unlocked"] * 1, "locked")
res = passk.measure(args)
expect(len(served) == 1 and "화면 잠김" in res["tasks"]["calc"]["runs"][0]["fail"] and "초기화 뒤" in res["tasks"]["calc"]["runs"][0]["fail"], "초기화 뒤 잠김 → 측정 지시는 안 보냄(초기화 1개뿐)")
# 7) caffeinate: 도는 동안만, 끝나면 안 남는다
with passk.keep_awake() as proc:
    time.sleep(0.2); alive = proc.poll() is None; os.kill(proc.pid, 0)
    cmd = subprocess.run(["ps", "-o", "command=", "-p", str(proc.pid)], capture_output=True, text=True).stdout
expect(alive and "caffeinate -d -i" in cmd and f"-w {os.getpid()}" in cmd, f"도는 동안 caffeinate 있음: {cmd.strip()}")
try: os.kill(proc.pid, 0); gone = False
except ProcessLookupError: gone = True
expect(gone and proc.poll() is not None, "with를 나온 뒤 caffeinate가 남지 않음")
try:
    with passk.keep_awake() as p2: raise RuntimeError("시험용 오류")
except RuntimeError: pass
time.sleep(0.2); expect(p2.poll() is not None, "중간에 오류가 나도 caffeinate가 꺼짐")
served.clear(); states([], "locked"); res = passk.measure(args)
left = subprocess.run(["pgrep", "-f", f"caffeinate -d -i -w {os.getpid()}"], capture_output=True, text=True).stdout.split()
expect(left == [], f"measure(잠김으로 끝남)가 끝난 뒤 남은 caffeinate {len(left)}개")
print("PASS")
