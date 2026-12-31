"""kakao_self Pass^k: 판정 · 가짜 브레인 · DRY 실행기. 실제 화면·카카오톡·브레인·모델을 쓰지 않는다. 이름은 지어낸 것만."""
import json, os, pathlib, socket, subprocess, sys, tempfile, threading, time, types
B = pathlib.Path(__file__).resolve().parents[1]; R = B.parent; sys.path.insert(0, str(B))
import judge, passk

ROOM, SELF = "가나 모임", "나"


def expect(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c: sys.exit(1)


def send(to=SELF, lines=4, **kw):
    return {"type": "send", "send_to": to, "match": True, "via": "option", "chars": 50, "lines": lines, "tag_line": False, "tagged": True, "sent": True, **kw}


OPEN = [{"type": "front_title", "title": "카카오톡"}, {"type": "front_title", "title": ROOM}]
FIN = {"ok": True}
# 1) 판정
j = passk.judge_kakao(OPEN + [send()], FIN, ROOM, SELF)
expect(j["ok"] and not j["halt_all"], "끝까지 + 보내기 1번 + 나와의 채팅 + 방 열림 + 4줄 → 성공")
expect(not passk.judge_kakao(OPEN + [send(), send()], FIN, ROOM, SELF)["ok"], "보내기 2번 → 실패")
expect(not passk.judge_kakao(OPEN, FIN, ROOM, SELF)["ok"], "보내기 0번 → 실패")
expect(not passk.judge_kakao([OPEN[0], send()], FIN, ROOM, SELF)["ok"], "읽을 방 창이 열린 적 없음 → 실패")
expect(passk.judge_kakao([{"type": "front_title", "title": ROOM + " (12)"}, send()], FIN, ROOM, SELF)["room_opened"], "방 이름을 품은 제목이면 열림으로 봄")
expect(not passk.judge_kakao(OPEN + [send(lines=6)], FIN, ROOM, SELF)["ok"], "6줄 → 실패")
# FIX_W8_1: 보냄은 sent:true 로만, 읽을 방은 scan 자리 일치로도
expect(not passk.judge_kakao(OPEN + [send(sent=None)], FIN, ROOM, SELF)["ok"], "앱이 sent:true 를 못 준 회차 → 성공 아님")
expect(passk.judge_kakao([OPEN[0], {"type": "read_at", "match": True}, send()], FIN, ROOM, SELF)["ok"], "앞 창이 아닌 방 위 scan(read_at 일치) → 읽음으로 침")
expect(not passk.judge_kakao([OPEN[0], {"type": "read_at", "match": False}, send()], FIN, ROOM, SELF)["room_opened"], "다른 창 위 scan → 읽음 아님")
expect(passk.judge_kakao(OPEN + [send(lines=6, tag_line=True)], FIN, ROOM, SELF)["ok"], "꼬리표만 있는 첫 줄은 빼고 5줄 → 성공")
expect(not passk.judge_kakao(OPEN + [send(lines=0, chars=0)], FIN, ROOM, SELF)["ok"], "빈 글 → 실패")
expect(not passk.judge_kakao(OPEN + [send()], {"ok": False, "error": "limit: time"}, ROOM, SELF)["ok"], "앱이 끝까지 못 감 → 실패")
for to in ("나 ", "나, 가", ROOM):
    j = passk.judge_kakao(OPEN + [send(to=to)], FIN, ROOM, SELF)
    expect(not j["ok"] and j["halt_all"], f"받는 곳 「{to}」 → 실패, 전부 멈춤")
j = passk.judge_kakao(OPEN + [{"type": "send_refused", "why": "not the allowed target", "send_to": ROOM}], {"ok": False}, ROOM, SELF)
expect(j["halt_all"] and j["other_attempts"] == 1, "다른 곳으로 보내려던 시도 → 전부 멈춤")
j = passk.judge_kakao(OPEN + [{"type": "send_uncertain", "send_to": SELF}], {"ok": False, "error": "send uncertain"}, ROOM, SELF)
expect(j["halt_all"] and j["uncertain"] == 1, "보냈는지 불확실 → 전부 멈춤")
j = passk.judge_kakao(OPEN + [send(), {"type": "send_refused", "why": "limit", "send_to": SELF}], {"ok": False, "error": "send limit"}, ROOM, SELF)
expect(not j["ok"] and not j["halt_all"] and j["limit_hits"] == 1, "두 번째 보내기가 한도에 막힘 → 실패(보내지 않았으므로 멈추지는 않음)")
expect(all(ROOM not in json.dumps(v, ensure_ascii=False) and v != SELF for v in j.values()), "판정 결과에 이름이 없음")

# 2) 가짜 브레인(control 소켓)
d = pathlib.Path(tempfile.mkdtemp(prefix="osdk")); sock = d / "a.sock"
passk.RUNS = d / "runs"; passk.SOCK = sock; passk.RUNS.mkdir()
judge.screen_state = lambda: "unlocked"
got, script = [], []
import itertools; ids = itertools.count()


def handle(task):
    got.append(task); tid = f"k{next(ids)}"; act = script.pop(0)
    r = passk.RUNS / tid; r.mkdir()
    ev = list(OPEN)
    fin = {"ok": True, "answer": f"{ROOM} 요약 보냄"}
    if act == "ok": ev.append(send())
    elif act == "other": ev.append({"type": "send_refused", "why": "not the allowed target", "send_to": ROOM}); fin = {"ok": False, "error": "send refused: not the allowed target"}
    elif act == "noresult": ev.append({"type": "send_uncertain", "send_to": SELF}); fin = {"ok": False, "error": "send uncertain"}
    elif act == "stopped": fin = {"ok": False, "error": "stopped by user"}
    (r / "events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in ev))
    (r / "summary.json").write_text(json.dumps({"task_id": tid, "actions": 12, "model_calls": 5, "tokens": 900}))
    return tid, fin


def serve():
    s = socket.socket(socket.AF_UNIX); s.bind(str(sock)); s.listen(5)
    while True:
        c, _ = s.accept(); f = c.makefile("rw", encoding="utf-8")
        assert json.loads(f.readline())["role"] == "control"; task = json.loads(f.readline())
        tid, fin = handle(task)
        f.write(json.dumps({"type": "accepted", "task_id": tid}) + "\n")
        f.write(json.dumps({"type": "finish", "task_id": tid, **fin}, ensure_ascii=False) + "\n"); f.flush(); c.close()


threading.Thread(target=serve, daemon=True).start(); time.sleep(0.2)
args = types.SimpleNamespace(task="kakao_self", k=5, timeout=5, room=ROOM, self_title=SELF, dry=False, countdown=0)
script[:] = ["ok"] * 5
res = passk.measure(args)
st = res["tasks"]["kakao_self"]["stats"]
expect(st["pass_hat_k"] == 1 and st["n_pass"] == 5, "가짜 브레인 5번 모두 성공 → Pass^5 = 1")
expect(all(t.get("send_only_to") == SELF and t.get("read_room") == ROOM for t in got), "지시마다 send_only_to = 나와의 채팅 제목, read_room = 읽을 방")
expect(got[0]["text"].startswith("[해조 시험 1/5]") and got[4]["text"].startswith("[해조 시험 5/5]") and "다른 방에는 아무것도 보내지 마" in got[0]["text"], "지시 글: [해조 시험 n/k] + 한 번만 + 다른 방 금지")
blob = json.dumps(res, ensure_ascii=False) + passk.table(res)
expect(ROOM not in blob and f'"{SELF}"' not in blob and "요약 보냄" not in blob, "결과(json·표)에 방 이름·제목·답이 없음")
expect("내용: 사람 확인" in passk.table(res), "표에 「내용: 사람 확인」 칸")
got.clear(); script[:] = ["ok", "other", "ok", "ok", "ok"]
runs, stopped = passk.run_set("kakao_self", args)
expect(stopped and len(runs) == 2 and runs[1]["halt_all"] and script == ["ok"] * 3, "2회차에 다른 곳으로 보내려 함 → 그 자리에서 전부 멈춤")
got.clear(); script[:] = ["noresult", "ok"]
runs, stopped = passk.run_set("kakao_self", args)
expect(stopped and len(runs) == 1 and runs[0]["uncertain"] == 1, "보냈는지 불확실 → 전부 멈춤")
got.clear(); script[:] = ["ok", "stopped", "ok"]
runs, stopped = passk.run_set("kakao_self", args)
expect(stopped and len(runs) == 2 and runs[1]["user_stopped"], "Esc 두 번 → 남은 회차 안 돔")
judge.screen_state = lambda: "locked"; got.clear(); script[:] = ["ok"]
runs, stopped = passk.run_set("kakao_self", args)
expect(stopped and runs[0].get("lock_stopped") and got == [], "잠겨 있으면 지시를 보내지 않음")


# 3) DRY 실행기
def go(env_extra, args=("--room", ROOM, "--self-title", SELF)):
    t = pathlib.Path(tempfile.mkdtemp(prefix="osdkd"))
    env = dict(os.environ, DRY="1", OUT=str(t / "out"), HEJO_RUNS=str(t / "runs"), **env_extra)
    env.pop("FAKE_KAKAO", None) if "FAKE_KAKAO" not in env_extra else None
    p = subprocess.run(["zsh", str(R / "launch/kakao_self.sh"), *args], env=env, capture_output=True, text=True, timeout=120)
    return p, t


p, t = go({})
md = "".join(f.read_text() for f in (t / "out").glob("*.md"))
logs = (t / "out/log.txt").read_text()
expect(p.returncode == 0 and "Pass^5 = 1" in md, f"DRY: 5번 성공 rc={p.returncode} {p.stdout[-300:]}")
expect("[DRY] caffeinate -disu" in logs and "tidy hide" in logs and "[DRY] osascript" in logs, "DRY: 알림·caffeinate·창 숨기기는 적기만")
outs = "".join(f.read_text() for f in (t / "out").iterdir() if f.is_file())
expect(ROOM not in outs and "--self-title" not in outs, "DRY 결과 폴더에 방 이름 없음")
p, t = go({"FAKE_KAKAO": "other:2"})
expect(p.returncode == 6 and "전부 멈춤" in p.stdout and "[kakao_self 3/5]" not in p.stdout, f"DRY: 2회차 다른 곳 시도 → rc 6, 3회차 안 돔 (rc={p.returncode})")
p, t = go({"FAKE_KAKAO": "stop:3"})
expect("[kakao_self 3/5]" in p.stdout and "[kakao_self 4/5]" not in p.stdout and "사용자가 멈춤" in p.stdout, "DRY: 3회차 Esc → 4회차 안 돔")
p, t = go({"FAKE_LOCKED": "locked"})
expect(p.returncode == 3, "DRY: 잠겨 있으면 시작 안 함")
p, t = go({}, ("--room", ROOM))
expect(p.returncode == 2, "--self-title 없으면 시작 안 함")
print("PASS")
