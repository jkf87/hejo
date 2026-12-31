#!/usr/bin/env python3
"""브레인 없이 맥 앱을 시험하는 가짜 브레인.
앱을 HEJO_DRYRUN=1(실제 키·클릭을 넣지 않음), HEJO_TEST_HOOKS=1 로 띄워
규격 왕복, 확인 창, 멈춤 시간, 다시 붙기를 잰다.
쓰는 법: python3 tests/fake_brain.py <앱 실행 파일> <소켓 경로> [case...]
case: roundtrip frameseq lock scroll openapp finish confirm stop synthetic reconnect (기본: 모두)
"""
import json, os, socket, subprocess, sys, time

APP, SOCK = sys.argv[1], sys.argv[2]
CASES = sys.argv[3:] or ["roundtrip", "frameseq", "lock", "scroll", "openapp", "finish", "confirm", "stop", "synthetic", "reconnect"]
fails = 0

def check(ok, name):
    global fails
    print(("PASS " if ok else "FAIL ") + name, flush=True)
    if not ok: fails += 1

class Peer:
    def __init__(self, conn):
        self.c = conn; self.buf = b""; self.c.settimeout(0.05)
    def send(self, **o):
        self.c.sendall((json.dumps(o, ensure_ascii=False) + "\n").encode())
    def recv(self, until, timeout=10.0):
        """until(msg) 가 참인 메시지가 올 때까지 받은 것을 모두 돌려준다."""
        got, end = [], time.time() + timeout
        while time.time() < end:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                m = json.loads(line); m["_rx"] = time.time(); got.append(m)
                if until(m): return got
            try:
                d = self.c.recv(65536)
                if not d: return got
                self.buf += d
            except socket.timeout:
                pass
        return got

if os.path.exists(SOCK): os.unlink(SOCK)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(SOCK); os.chmod(SOCK, 0o600); srv.listen(1)
env = dict(os.environ, HEJO_SOCK=SOCK, HEJO_DRYRUN="1", HEJO_TEST_HOOKS="1")
t_launch = time.time()
proc = subprocess.Popen([APP], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
srv.settimeout(20)
try:
    conn, _ = srv.accept()
    p = Peer(conn)
    first = p.recv(lambda m: m.get("type") == "screen", 5)
    check(first and first[0] == {"type": "hello", "role": "mac", "v": 1, "_rx": first[0]["_rx"]}, f"첫 줄 hello (연결까지 {first[0]['_rx']-t_launch:.2f}초)")
    locks = [m for m in first if m.get("type") == "lock"]
    check(locks and locks[0]["locked"] is False, f"연결 직후 lock 한 번 ({locks[:1]})")
    scr = first[-1]
    check(scr.get("type") == "screen" and scr["w"] > 0 and scr["scale"] in (1, 2), f"screen {scr.get('w')}x{scr.get('h')} 배율 {scr.get('scale')}")

    if "roundtrip" in CASES:
        p.send(type="_test", cmd="geometry")
        geo = p.recv(lambda m: m.get("type") == "_test_report", 3)[-1]
        print(f"  기하: 프레임 {geo['frameW']}x{geo['frameH']}, 화면 {geo['bounds']}, 배율 {geo['scale']}")
        p.send(type="status", state="thinking", text="생각 중")
        items = [
            {"id": "a1", "op": "move", "x": 100, "y": 100},
            {"id": "a2", "op": "click", "x": 200, "y": 150, "button": "left", "count": 2},
            {"id": "a3", "op": "hotkey", "keys": ["cmd", "space"]},
            {"id": "a4", "op": "text", "text": "안녕 123"},
            {"id": "a5", "op": "press", "key": "return"},
            {"id": "a6", "op": "ink", "text": "답: 42", "x": 500, "y": 300},
            {"id": "a7", "op": "inspect"},
            {"id": "a8", "op": "nope"},
            {"id": "a9", "op": "stop", "ok": True, "answer": "42"},
        ]
        p.send(type="actions", task_id="t1", batch=1, items=items)
        got = [m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "a9", 15) if m.get("type") == "result"]
        ids = [m["id"] for m in got]
        check(ids == [i["id"] for i in items], f"결과 9개가 순서대로 ({ids})")
        by = {m["id"]: m for m in got}
        check(all(by[k]["ok"] for k in ["a1", "a2", "a3", "a4", "a5", "a6", "a9"]), "동작 7종 ok")
        check(by["a8"]["ok"] is False and "모르는" in by["a8"]["error"], f"모르는 op 는 error ({by['a8']['error']})")
        print(f"  inspect: ok={by['a7']['ok']} error={by['a7']['error']}")
        dt = by["a4"]["t_end"] - by["a4"]["t_start"]
        check(dt >= 6 * 0.035, f"글 6자 ≥ 키 사이 35ms ({dt*1000:.0f}ms)")
        check(all(set(m) >= {"type","task_id","id","ok","t_start","t_end","error"} for m in got), "result 필드 규격")
        p.send(type="finish", task_id="t1", ok=True, answer="42", error=None)
        p.send(type="status", state="idle", text="")

    if "frameseq" in CASES:
        # 모델이 본 프레임(frame_seq)의 geometry 가 없으면 좌표 동작을 하지 않는다.
        p.send(type="actions", task_id="f1", batch=1, frame_seq=999,
               items=[{"id": "f1", "op": "hotkey", "keys": ["cmd", "a"]}, {"id": "f2", "op": "click", "x": 10, "y": 10}])
        got = [m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "f2", 5) if m.get("type") == "result"]
        by = {m["id"]: m for m in got}
        check(by.get("f1", {}).get("ok") is True and by.get("f2", {}).get("ok") is False and "frame_seq" in (by.get("f2", {}).get("error") or ""),
              f"모르는 frame_seq: 키는 하고 클릭은 안 함 ({by.get('f2', {}).get('error')})")

    if "lock" in CASES:
        def guard(**kw):
            p.send(type="_test", cmd="set_guard", **kw)
            return p.recv(lambda m: m.get("type") == "_test_report", 3)
        def posted():
            p.send(type="_test", cmd="posted")
            return p.recv(lambda m: m.get("type") == "_test_report", 3)[-1]["posted"]
        p.send(type="actions", task_id="L1", batch=1, items=[
            {"id": "L1", "op": "text", "text": "가" * 20}, {"id": "L2", "op": "press", "key": "return"},
            {"id": "L3", "op": "click", "x": 5, "y": 5}, {"id": "L4", "op": "ink", "text": "답", "x": 5, "y": 5}])
        time.sleep(0.2)
        got = guard(locked=True)
        n_lock = got[-1]["posted"]
        got += p.recv(lambda m: m.get("type") == "result" and m.get("id") == "L4", 5)
        lk = [m for m in got if m.get("type") == "lock"]
        check(lk and lk[-1]["locked"] is True, "잠기면 lock true 를 보냄")
        res = {m["id"]: m for m in got if m.get("type") == "result"}
        errs = [res.get(k, {}).get("error") for k in ["L1", "L2", "L3", "L4"]]
        check(errs == ["screen locked"] * 4, f"묶음 중간에 잠김 → 남은 동작 모두 screen locked ({errs})")
        check(posted() == n_lock, f"잠긴 뒤 넣은 이벤트 0개 (잠길 때 {n_lock})")
        p.send(type="capture")
        fr = [m for m in p.recv(lambda m: m.get("type") == "frame", 1.0) if m.get("type") == "frame"]
        check(not fr, "잠긴 동안 capture → 프레임 0장")
        got = guard(locked=False, secure=True)
        lk = [m for m in got if m.get("type") == "lock"]
        check(lk and lk[-1]["locked"] is False, "풀리면 lock false 를 보냄")
        n0 = posted()
        p.send(type="actions", task_id="S1", batch=1, items=[{"id": "S1", "op": "text", "text": "pw"}, {"id": "S2", "op": "press", "key": "return"}])
        res = {m["id"]: m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "S2", 5) if m.get("type") == "result"}
        check([res.get(k, {}).get("error") for k in ["S1", "S2"]] == ["secure field"] * 2 and posted() == n0, "암호 칸 → text·press 넣지 않음")
        guard(secure=False)
        p.send(type="actions", task_id="U1", batch=1, items=[{"id": "U1", "op": "text", "text": "12"}, {"id": "U2", "op": "press", "key": "return"}])
        res = {m["id"]: m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "U2", 5) if m.get("type") == "result"}
        check(all(res.get(k, {}).get("ok") for k in ["U1", "U2"]) and posted() > n0, "풀리면 다시 넣음")


    def last():
        p.send(type="_test", cmd="last")
        return [m for m in p.recv(lambda m: m.get("type") == "_test_report", 3) if m.get("type") == "_test_report"][-1]

    if "scroll" in CASES:
        n0 = last()["posted"]
        p.send(type="actions", task_id="SC", batch=1, items=[
            {"id": "c1", "op": "scroll", "x": 300, "y": 200, "dir": "up", "px": 400},
            {"id": "c2", "op": "scroll", "x": 300, "y": 200, "dir": "down", "px": 120},
            {"id": "c3", "op": "scroll", "x": 300, "y": 200, "dir": "left", "px": 120}])
        res = {m["id"]: m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "c3", 8) if m.get("type") == "result"}
        L = last()
        st = L.get("scroll", {}).get("steps", [])
        check(res.get("c1", {}).get("ok") and res.get("c2", {}).get("ok"), f"scroll up·down ok ({res.get('c1', {}).get('t_end', 0) - res.get('c1', {}).get('t_start', 0):.2f}초)")
        check(st and all(-30 <= v < 0 for v in st), f"down 은 음수 30pt 이하로 나눔 ({len(st)}번, 합 {sum(st)}pt)")
        check(res.get("c3", {}).get("ok") is False, f"dir 잘못 → error ({res.get('c3', {}).get('error')})")
        print(f"  넣은 이벤트 {L['posted'] - n0}개 (포인터 옮김 2 + 굴림)")
        # 굴리는 도중 멈춤
        p.send(type="actions", task_id="SS", batch=1, items=[
            {"id": "d1", "op": "scroll", "x": 300, "y": 200, "dir": "up", "px": 2000}, {"id": "d2", "op": "click", "x": 1, "y": 1}])
        time.sleep(0.3)
        p.send(type="_test", cmd="user_esc_esc")
        got = p.recv(lambda m: m.get("type") == "_test_report", 3)
        rep = [m for m in got if m.get("type") == "_test_report"]
        res = [m for m in got + p.recv(lambda m: False, 0.3) if m.get("type") == "result"]
        halt = (rep[0]["t_idle"] - rep[0]["t_esc"]) * 1000 if rep else -1
        check(rep and halt < 100 and all(m["id"] == "d1" and m["error"] == "stopped" for m in res), f"굴리는 도중 멈춤 {halt:.1f}ms, 남은 클릭 버림")

    if "openapp" in CASES:
        p.send(type="_test", cmd="find_app", names=["카카오톡", "KakaoTalk", "카톡", "계산기", "Calculator", "텍스트 편집기", "TextEdit", "../Calculator"])
        f = p.recv(lambda m: m.get("type") == "_test_report", 3)[-1]["found"]
        base = lambda v: v.rsplit("/", 1)[-1] if v else None
        print("  찾기만(열지 않음): " + ", ".join(f"{k}→{base(v)}" for k, v in f.items()))
        kakao = os.path.exists("/Applications/KakaoTalk.app")
        check((not kakao) or (base(f["카카오톡"]) == base(f["KakaoTalk"]) == "KakaoTalk.app"), "카카오톡·KakaoTalk → KakaoTalk.app")
        check(f["카톡"] is None and f["../Calculator"] is None, "카톡·경로 → 못 찾음")
        check(base(f["계산기"]) == base(f["Calculator"]) == "Calculator.app" and base(f["텍스트 편집기"]) == base(f["TextEdit"]) == "TextEdit.app", "계산기/Calculator, 텍스트 편집기/TextEdit")
        p.send(type="actions", task_id="OA", batch=1, items=[
            {"id": "o1", "op": "open_app", "name": "계산기"}, {"id": "o2", "op": "open_app", "name": "카톡"},
            {"id": "o3", "op": "open_app", "name": "/Applications/KakaoTalk.app"}])
        res = {m["id"]: m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "o3", 5) if m.get("type") == "result"}
        errs = [res.get(k, {}).get("error") for k in ["o1", "o2", "o3"]]
        check(errs == [None, "app not found", "app not found"] and (last().get("open_app") or "").endswith("Calculator.app"), f"open_app(시험 앱은 열지 않음): {errs}")
        p.send(type="_test", cmd="set_guard", locked=True); p.recv(lambda m: m.get("type") == "_test_report", 3)
        p.send(type="actions", task_id="OL", batch=1, items=[{"id": "o4", "op": "open_app", "name": "계산기"}, {"id": "o5", "op": "scroll", "x": 1, "y": 1, "dir": "up", "px": 100}])
        res = {m["id"]: m for m in p.recv(lambda m: m.get("type") == "result" and m.get("id") == "o5", 5) if m.get("type") == "result"}
        check([res.get(k, {}).get("error") for k in ["o4", "o5"]] == ["screen locked"] * 2, "잠기면 open_app·scroll screen locked")
        p.send(type="_test", cmd="set_guard", locked=False); p.recv(lambda m: m.get("type") == "_test_report", 3)

    if "finish" in CASES:
        def fin(**kw):
            p.send(type="finish", task_id="F", **kw); time.sleep(0.1); return last()
        L = fin(ok=True, answer="42", error=None)
        check(L["finish"] == {"kind": "short", "text": "42"} and "result_window" not in L, f"짧은 답 → 상태 띠 ({L['finish']})")
        long = "오늘 카톡방 글 정리:\n1. 회의 3시\n2. 자료 마감 금요일"
        L = fin(ok=True, answer=long, error=None)
        check(L["finish"]["kind"] == "long" and L["result_window"] == {"text": long, "ok": True}, "줄바꿈 답 → 결과 창")
        L = fin(ok=False, answer="", error="screen locked")
        check(L["finish"] == {"kind": "short", "text": "화면이 잠겨서 멈췄어요."}, f"answer 없는 실패 → 한국어 한 줄 ({L['finish']['text']})")
        fl = "3분 제한에 걸려 멈췄어요. 카카오톡 창을 찾았지만 오늘 글 위쪽까지 다 읽지 못했어요."
        L = fin(ok=False, answer=fl, error="time limit")
        check(L["finish"]["kind"] == "long" and L["result_window"] == {"text": fl, "ok": False}, "긴 실패 답 → 결과 창(실패 표시)")

    if "confirm" in CASES:
        p.send(type="confirm", id="c1", text="이 파일을 지울까요? (시험)")
        time.sleep(0.3)
        p.send(type="_test", cmd="confirm_synthetic_click")
        r = p.recv(lambda m: m.get("type") == "_test_report", 3)[-1]
        check(r["open"] and r["marked_blocked"] and r["recent_post_blocked"], f"앱이 만든 클릭 막음 (표식 {r['marked_blocked']}, 0.3초 안 {r['recent_post_blocked']})")
        print(f"  참고: 표식 없고 오래된 in-process 이벤트 막힘={r['plain_blocked']}")
        # 확인 창이 열린 동안 동작은 기다린다.
        p.send(type="actions", task_id="t2", batch=1, items=[{"id": "b1", "op": "move", "x": 10, "y": 10}])
        early = p.recv(lambda m: m.get("type") == "result", 0.6)
        check(not [m for m in early if m.get("type") == "result"], "확인 창이 열린 동안 동작을 실행하지 않음")
        p.send(type="_test", cmd="confirm_answer", allow=True)
        got = p.recv(lambda m: m.get("type") == "result", 3)
        rep = [m for m in got if m.get("type") == "confirm_reply"]
        check(rep and rep[0]["id"] == "c1" and rep[0]["allow"] is True, f"confirm_reply {rep[:1]}")
        check(any(m.get("type") == "result" and m["id"] == "b1" for m in got), "답한 뒤 기다리던 동작 실행")

    if "stop" in CASES:
        lat = []
        for rnd in range(5):
            p.send(type="actions", task_id=f"s{rnd}", batch=1, items=[
                {"id": "x1", "op": "text", "text": "가" * 200}, {"id": "x2", "op": "click", "x": 1, "y": 1}])
            time.sleep(0.4)
            t_send = time.time()
            p.send(type="_test", cmd="user_esc_esc")
            got = p.recv(lambda m: m.get("type") == "_test_report", 3)
            stop = [m for m in got if m.get("type") == "stop"]
            rep = [m for m in got if m.get("type") == "_test_report"]
            res = [m for m in got if m.get("type") == "result"]
            late = p.recv(lambda m: False, 0.3)
            ok = bool(stop and rep) and all(m["id"] == "x1" and m["error"] == "stopped" for m in res) \
                 and not [m for m in late if m.get("type") == "result"]
            halt = (rep[0]["t_idle"] - rep[0]["t_esc"]) * 1000 if rep else -1
            stop_rx = (stop[0]["_rx"] - t_send) * 1000 if stop else -1
            lat.append(halt)
            check(ok and halt < 1000, f"멈춤 {rnd+1}: 실행 멈춤 {halt:.1f}ms, stop 도착(왕복) {stop_rx:.1f}ms, 남은 x2 버림")
        print(f"  멈춤 최대 {max(lat):.1f}ms (기준 1000ms)")

    if "synthetic" in CASES:
        p.send(type="actions", task_id="y", batch=1, items=[{"id": "y1", "op": "text", "text": "나" * 30}])
        time.sleep(0.2)
        p.send(type="_test", cmd="synthetic_esc_esc")
        got = p.recv(lambda m: m.get("type") == "_test_report", 3)
        r = [m for m in got if m.get("type") == "_test_report"][0]
        check(r["busy"] and not [m for m in got if m.get("type") == "stop"], f"앱이 넣은 Esc 두 번으로는 멈추지 않음 (무시 {r['ignored']}회)")
        p.recv(lambda m: m.get("type") == "result", 5)

    if "reconnect" in CASES:
        conn.close(); t0 = time.time()
        conn, _ = srv.accept()
        p = Peer(conn)
        h = p.recv(lambda m: m.get("type") == "hello", 5)
        check(bool(h), f"끊은 뒤 다시 붙음 {time.time()-t0:.2f}초")
        srv.close(); os.unlink(SOCK); conn.close(); t0 = time.time()
        time.sleep(1.5)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(SOCK); srv.listen(1); srv.settimeout(10)
        conn, _ = srv.accept()
        check(True, f"소켓 파일이 없어졌다 다시 생겨도 붙음 (끊고 {time.time()-t0:.2f}초)")
finally:
    proc.terminate(); proc.wait(5)
    try: os.unlink(SOCK)
    except OSError: pass
print("ALL PASS" if fails == 0 else f"{fails} FAIL")
sys.exit(1 if fails else 0)
