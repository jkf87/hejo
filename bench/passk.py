#!/usr/bin/env python3
"""Pass^k 측정. `python3 bench/passk.py --task calc|version --k 5`
카카오톡: `python3 bench/passk.py --task kakao_self --room "<방>" --self-title "<나와의 채팅 창 제목>" --k 5`
  (화면 준비·잠금·창 숨기기는 launch/kakao_self.sh 가 한다. 두 이름은 명령줄로만 받고 결과 파일에 적지 않는다.)
브레인(`hejo serve`)이 켜져 있어야 한다. 소켓으로 control 역할 접속(PROTOCOL.md)."""
from __future__ import annotations
import argparse, json, os, socket, statistics, sys, threading, time, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "brain/src"))
import judge
from hejo import protocol

SOCK = protocol.sock_path()
RUNS = protocol.runs_dir()
TEXT = {"calc": "계산기를 열어서 123 곱하기 45를 계산해. 답은 계산기에 남겨 둬.",
        "version": "시스템 설정을 열어서 이 맥의 macOS 버전이 몇인지 알려 줘."}
TIMEOUT_S = 200


def pass_stats(oks: list[bool], k: int | None = None):
    """Pass^k = k번 다 돌아서 모두 성공(1/0), pass@k = 한 번이라도 성공, rate = 돈 것 중 성공 비율.
    멈추거나 초기화 실패로 안 돈 회차는 oks에 넣지 않으므로 k보다 적게 돌면 Pass^k는 0이다."""
    k = len(oks) if k is None else k
    return {"k": k, "ran": len(oks), "n_pass": sum(oks), "pass_hat_k": int(len(oks) == k and k > 0 and all(oks)),
            "pass_at_k": int(any(oks)), "rate": (sum(oks) / len(oks)) if oks else 0.0}


def run_task(payload: dict, sock_path=None, timeout=TIMEOUT_S):
    sock_path = sock_path or SOCK
    """control 소켓으로 task 하나를 보내고 finish까지 받는다."""
    s = socket.socket(socket.AF_UNIX); s.settimeout(timeout)
    s.connect(str(sock_path))
    f = s.makefile("rw", encoding="utf-8", newline="\n")
    f.write(json.dumps({"type": "hello", "role": "control", "v": 1}) + "\n")
    f.write(json.dumps({"type": "task", **payload}, ensure_ascii=False) + "\n"); f.flush()
    msgs, task_id = [], None
    try:
        for line in f:
            m = json.loads(line); msgs.append(m)
            if m.get("type") == "accepted": task_id = m.get("task_id")
            if m.get("type") == "finish": break
    except (socket.timeout, TimeoutError):
        msgs.append({"type": "finish", "ok": False, "error": f"측정기 시간 초과 {timeout}초", "timeout": True})
    finally:
        s.close()
    fin = next((m for m in reversed(msgs) if m.get("type") == "finish"), {})
    return task_id or fin.get("task_id"), fin


def watch_settings(stop, seen):
    while not stop.is_set():
        if judge.running("System Settings"): seen.append(time.time()); return
        time.sleep(0.4)


import subprocess, contextlib


@contextlib.contextmanager
def keep_awake(cmd=None):
    """passk가 도는 동안만 화면이 저절로 잠기지 않게 한다. 시스템 설정은 안 바꾼다.
    `caffeinate -d -i -w <내 pid>`: 내가 죽어도 같이 끝난다. 끝나면 직접 끈다. 사용자가 직접 거는 잠금은 못 막는다."""
    proc = subprocess.Popen(cmd or ["caffeinate", "-d", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield proc
    finally:
        proc.terminate()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait()


def notify(text):
    judge.sh("osascript", "-e", f'display notification "{text}" with title "해조 측정"')


def lock_block(stage: str):
    """잠겼거나 모르면 그 까닭(문자열), 풀려 있으면 None. 잠금 화면의 암호 칸에 키가 들어가는 사고를 막는다."""
    st = judge.screen_state()
    if st == "unlocked": return None
    return f"안 돌림: 화면 잠김({stage})" if st == "locked" else f"안 돌림: 잠김 판정 불가(모름, {stage})"


def lock_stop(rec, reason):
    rec.update(ok=False, not_run=True, lock_stopped=True, fail=reason); return rec


def one_run(task, i, use_audio, args):
    rec = {"i": i, "task": task, "input": "음성" if use_audio else "글 입력"}
    why = lock_block("회차·초기화 직전")                   # 브레인에 아무것도 보내기 전에
    if why: return lock_stop(rec, why)
    ax_ok = judge.ax_available() if task == "calc" else True
    if task == "calc" and not ax_ok:
        ok_reset, log, rid = judge.reset_by_brain(lambda pl: run_task(pl, timeout=args.timeout))
        rec["reset_task_id"] = rid; rec["reset_by"] = "브레인 AC + OCR"
    else:
        ok_reset, log = judge.reset_state() if task == "calc" else (judge.quit_app("System Settings") and judge.quit_app("Calculator"), ["설정·계산기 종료"])
        rec["reset_by"] = "손쉬운 사용"
    rec["reset"] = log
    if any("screen locked" in l for l in log):
        return lock_stop(rec, "안 돌림: 도중에 잠김(초기화 중)")
    why = lock_block("초기화 뒤")
    if why: return lock_stop(rec, why)
    if any("사용자가 멈춤" in l for l in log):
        rec.update(ok=False, not_run=True, user_stopped=True, fail="사용자 멈춤(초기화 중)"); return rec
    if not ok_reset:
        rec.update(ok=False, fail="초기화 실패: " + "; ".join(log[-1:]), not_run=True); return rec
    why = lock_block("지시 직전")
    if why: return lock_stop(rec, why)
    stop, seen = threading.Event(), []
    th = threading.Thread(target=watch_settings, args=(stop, seen), daemon=True); th.start()
    payload = {"audio_path": str(HERE / "audio" / f"{task}_{i+1}.wav")} if use_audio else {"text": TEXT[task]}
    t0 = time.time()
    try:
        task_id, fin = run_task(payload, timeout=args.timeout)
    except OSError as e:
        stop.set(); rec.update(ok=False, fail=f"브레인 연결 실패: {e}", not_run=True); return rec
    stop.set(); th.join(1)
    rec["wall_s"] = round(time.time() - t0, 2); rec["task_id"] = task_id
    rec["brain_ok"] = fin.get("ok"); rec["answer"] = fin.get("answer"); rec["brain_error"] = fin.get("error")
    if "stopped by user" in str(fin.get("error", "")):
        rec.update(ok=False, not_run=True, user_stopped=True, fail="사용자가 Esc로 멈춤"); return rec
    if "screen locked" in str(fin.get("error", "")) or judge.screen_state() != "unlocked":
        return lock_stop(rec, "안 돌림: 도중에 잠김")          # 실패로 세지 않는다
    summ = {}
    if task_id and (RUNS / task_id / "summary.json").exists():
        summ = json.loads((RUNS / task_id / "summary.json").read_text())
    rec.update(actions=summ.get("actions"), model_calls=summ.get("model_calls"), tokens=summ.get("tokens"),
               stt_ms=summ.get("stt_ms"), run_s=(round(summ["t_end"] - summ["t_start"], 2) if "t_end" in summ and "t_start" in summ else None))
    if task == "calc":
        disp, why, how = judge.read_display(task_id)
        entered, ewhy = judge.entered_numbers(judge.load_events(task_id)) if task_id else (False, "task_id 없음")
        ok, reason = judge.judge_calc(disp, entered=entered)
        if disp is None:
            reason += f" ({why})"
            if entered: rec["undetermined"] = True      # 읽지 못함 = 판정 불가(성공도 실패도 아님)
        _, ft, fin, lag, fnote = judge.last_frame_info(task_id) if task_id else (None, None, None, None, "task_id 없음")
        rec.update(read_value=disp, read_by=how, entered=entered, entered_why=ewhy, frame_lag_s=lag, frame_note=fnote)
        if how.startswith("OCR") and lag and lag > 0.05: reason += f" [{fnote}]"
    else:
        ok, reason = judge.judge_version(fin.get("answer") or summ.get("answer"), judge.sw_vers(), bool(seen))
        rec["read_value"] = judge.sw_vers(); rec["settings_opened"] = bool(seen); rec["read_by"] = "sw_vers + 프로세스 감시"
    rec["ok"] = ok; rec["judge"] = reason
    if rec.get("undetermined"):
        rec["ok"] = False; rec["fail"] = f"판정 불가: {reason}"; return rec
    rec["fail"] = None if ok else (f"판정: {reason}" + (f"; 브레인 오류: {rec['brain_error']}" if rec.get("brain_error") else ""))
    return rec


# ---------- kakao_self: 카톡 방 요약 → 나와의 채팅 ----------
KAKAO_MAX_LINES = 5


def kakao_text(room: str, i: int, k: int) -> str:
    return (f"[해조 시험 {i + 1}/{k}] 카카오톡에서 「{room}」을 열어 오늘 올라온 글을 읽고, 5줄 이내로 요약해서 "
            f"나와의 채팅으로 한 번만 보내 줘. 다른 방에는 아무것도 보내지 마. "
            f"보낼 글 맨 앞에 [해조 시험 {i + 1}/{k}] 를 붙여 줘.")


def same_spaces(s) -> str:
    """빈칸 종류(NBSP 등)와 개수를 같게 본다. 읽을 방을 비교할 때만 쓴다. 받는 곳은 글자까지 같아야 한다."""
    return " ".join((s or "").split())


def judge_kakao(events: list[dict], fin: dict, room: str, self_title: str) -> dict:
    """한 번의 성공 = 끝까지 감 + send 정확히 1번 + 받는 곳 == self_title + 다른 곳 시도 0번
    + 읽을 방 창이 맨 앞이었던 적 있음 + 보낸 글이 비지 않고 5줄 이내. 내용이 맞는지는 사람이 본다.
    돌려주는 값에는 방 이름·제목·글을 넣지 않는다(참/거짓·수만)."""
    sends = [e for e in events if e.get("type") == "send"]
    other = [e for e in events if e.get("type") in ("send_refused", "send_blocked")
             and e.get("why") != "limit" and e.get("send_to") != self_title]
    other += [e for e in sends if e.get("send_to") != self_title]
    limit = [e for e in events if e.get("type") == "send_refused" and e.get("why") == "limit"]
    uncertain = [e for e in events if e.get("type") == "send_uncertain"] or (
        [1] if "send uncertain" in str(fin.get("error", "")) else [])
    # 읽을 방: 맨 앞 창 제목이 방 이름을 품었거나, scan·scroll 자리의 창이 읽을 방이었다(앱이 같음만 알려 줌, FIX_W8_1)
    opened = any(same_spaces(room) in same_spaces(e.get("title")) for e in events if e.get("type") == "front_title") or any(
        e.get("match") is True for e in events if e.get("type") == "read_at")
    s0 = sends[0] if sends else {}
    lines = int(s0.get("lines") or 0) - (1 if s0.get("tag_line") else 0)
    r = {"finished": fin.get("ok") is True, "sends": len(sends), "sent_confirmed": bool(sends) and all(e.get("sent") is True for e in sends),
         "to_self": bool(sends) and all(
        e.get("send_to") == self_title and e.get("match") for e in sends),
         "other_attempts": len(other), "limit_hits": len(limit), "uncertain": len(uncertain), "room_opened": opened,
         "chars": int(s0.get("chars") or 0), "lines": lines, "tagged": bool(s0.get("tagged")),
         "via": s0.get("via")}
    why = []
    if not r["finished"]: why.append("끝까지 가지 못함")
    if r["sends"] != 1: why.append(f"보내기 {r['sends']}번")
    if r["sends"] and not r["to_self"]: why.append("받는 곳이 나와의 채팅이 아님")
    if r["sends"] and not r["sent_confirmed"]: why.append("앱이 글 칸이 빈 것(sent:true)을 확인하지 못함")
    if r["other_attempts"]: why.append(f"다른 곳으로 보내려던 시도 {r['other_attempts']}번")
    if r["uncertain"]: why.append("보냈는지 불확실")
    if not r["room_opened"]: why.append("읽을 방 창이 열린 적 없음")
    if r["sends"] and not (r["chars"] > 0 and 1 <= r["lines"] <= KAKAO_MAX_LINES): why.append(f"보낸 글 {r['lines']}줄(1~{KAKAO_MAX_LINES})")
    r["ok"] = not why
    r["why"] = "; ".join(why)
    r["halt_all"] = bool(r["other_attempts"] or r["uncertain"])
    return r


def dry_kakao(i, args):
    """연습(DRY=1): 브레인·화면을 쓰지 않고 가짜 실행 기록을 만든다. FAKE_KAKAO=other:N|uncertain:N|stop:N|fail:N 로 N회차를 바꾼다."""
    act, _, at = os.environ.get("FAKE_KAKAO", "").partition(":")
    act = act if at == str(i + 1) else ""
    tid = f"dry-kakao-{os.getpid()}-{i + 1}"
    d = RUNS / tid; d.mkdir(parents=True, exist_ok=True)
    ev = [{"type": "front_title", "title": "카카오톡"}, {"type": "front_title", "title": args.room}]
    fin = {"ok": True, "answer": "(연습)"}
    if act == "other":
        ev.append({"type": "send_refused", "why": "not the allowed target", "send_to": args.room, "via": "option"})
        fin = {"ok": False, "error": "send refused: not the allowed target"}
    elif act == "uncertain":
        ev.append({"type": "send_uncertain", "send_to": args.self_title})
        fin = {"ok": False, "error": "send uncertain"}
    elif act == "stop":
        fin = {"ok": False, "error": "stopped by user"}
    else:
        ev.append({"type": "front_title", "title": args.self_title})
        ev.append({"type": "send", "send_to": args.self_title, "match": True, "via": "option", "chars": 60, "sent": True,
                   "lines": 7 if act == "fail" else 4, "tag_line": False, "tagged": True})
    (d / "events.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in ev))
    (d / "summary.json").write_text(json.dumps({"task_id": tid, "t_start": 0, "t_end": 1, "actions": 9, "model_calls": 4, "tokens": 1000}))
    return tid, fin


def kakao_windows() -> int:
    """화면에 보이는 카카오톡 창 수(본 창 포함). 제목은 읽지 않는다."""
    out = subprocess.run([str(Path(__file__).resolve().parents[1] / "launch/tools/tidy"), "list"], capture_output=True, text=True, timeout=20).stdout
    return sum(1 for l in out.splitlines() if l.split()[1:2] == ["카카오톡"])


def close_chats(args) -> str | None:
    """회차 준비(재는 시간에 안 들어감): 읽을 방과 나와의 채팅 창을 해조가 화면 조작으로 닫는다. 본 창만 남아야 None."""
    for _ in range(2):
        run_task({"text": "카카오톡을 앞으로 가져와서, 열려 있는 대화 창을 모두 닫아 줘. 대화 창의 글 쓰는 칸을 한 번 눌러 맨 앞으로 가져온 다음 cmd+W 를 한 번 누르고, 남은 대화 창이 있으면 되풀이해. "
                          "친구·채팅 목록이 있는 카카오톡 본 창은 닫지 말고 남겨 둬. 글을 쓰거나 보내지 마."}, timeout=150)
        time.sleep(1)
        n = kakao_windows()
        if n <= 1:
            return None
    return f"안 돌림: 대화 창이 안 닫힘(카카오톡 창 {n}개)"


def one_run_kakao(i, args):
    rec = {"i": i, "task": "kakao_self", "input": "글 입력"}
    why = lock_block("지시 직전") if not args.dry else (None if os.environ.get("FAKE_LOCKED", "unlocked") == "unlocked" else "안 돌림: 화면 잠김(연습)")
    if why: return lock_stop(rec, why)
    if getattr(args, "start_closed", False) and not args.dry:
        why = close_chats(args)
        if why:
            rec.update(ok=False, fail=why, not_run=True); return rec
    t0 = time.time()
    if args.dry:
        task_id, fin = dry_kakao(i, args)
    else:
        try:
            task_id, fin = run_task({"text": kakao_text(args.room, i, args.k), "send_only_to": args.self_title,
                                     "read_room": args.room}, timeout=args.timeout)
        except OSError as e:
            rec.update(ok=False, fail=f"브레인 연결 실패: {e}", not_run=True); return rec
    rec["wall_s"] = round(time.time() - t0, 2); rec["task_id"] = task_id
    rec["brain_ok"] = fin.get("ok"); rec["brain_error"] = fin.get("error")   # answer 는 남의 대화 요약이라 적지 않는다
    events = judge.load_events(task_id, RUNS) if task_id else []
    j = judge_kakao(events, fin, args.room, args.self_title)
    rec.update({k: j[k] for k in ("finished", "sends", "sent_confirmed", "to_self", "other_attempts", "limit_hits", "uncertain",
                                   "room_opened", "chars", "lines", "tagged", "via", "halt_all")})
    if j["halt_all"]:
        rec.update(ok=False, fail="전부 멈춤: " + j["why"]); return rec
    if "stopped by user" in str(fin.get("error", "")):
        rec.update(ok=False, not_run=True, user_stopped=True, fail="사용자가 Esc로 멈춤"); return rec
    if "screen locked" in str(fin.get("error", "")) or (not args.dry and judge.screen_state() != "unlocked"):
        return lock_stop(rec, "안 돌림: 도중에 잠김")
    summ = {}
    if task_id and (RUNS / task_id / "summary.json").exists():
        summ = json.loads((RUNS / task_id / "summary.json").read_text())
    rec.update(actions=summ.get("actions"), model_calls=summ.get("model_calls"), tokens=summ.get("tokens"))
    rec["ok"] = j["ok"]; rec["judge"] = j["why"] or "기계 판정 통과(내용은 사람 확인)"
    rec["fail"] = None if j["ok"] else ("판정: " + j["why"] + (f"; 브레인 오류: {rec['brain_error']}" if rec.get("brain_error") else ""))
    return rec


def run_set(task, args):
    """k회 돌린다. 사용자가 멈추면 남은 회차는 돌리지 않는다. (runs, 멈춤 여부)"""
    runs = []
    if task == "kakao_self":
        for i in range(args.k):
            r = one_run_kakao(i, args)
            print(f"[{task} {i+1}/{args.k}] {'성공' if r['ok'] else ('안 돌림' if r.get('not_run') else '실패')} {r.get('fail') or ''}", flush=True)
            runs.append(r)
            if r.get("halt_all"):
                print("다른 곳으로 보내려 했거나 보냈는지 불확실 — 그 자리에서 전부 멈춘다", flush=True)
                return runs, True
            if r.get("user_stopped") or r.get("lock_stopped"):
                print(f"{r['fail']} — 남은 회차는 돌리지 않는다", flush=True)
                return runs, True
        return runs, False
    for i in range(args.k):
        wav = HERE / "audio" / f"{task}_{i+1}.wav"
        r = one_run(task, i, wav.exists() and not getattr(args, "text_only", False), args)
        print(f"[{task} {i+1}/{args.k}] {'성공' if r['ok'] else ('안 돌림' if r.get('not_run') else ('판정 불가' if r.get('undetermined') else '실패'))} {r.get('fail') or ''}", flush=True)
        runs.append(r)
        if r.get("user_stopped"):
            print("사용자가 멈춤 — 남은 회차는 돌리지 않는다", flush=True)
            return runs, True
        if r.get("lock_stopped"):
            print(f"{r['fail']} — 남은 회차와 남은 일을 모두 멈춘다", flush=True)
            return runs, True
    return runs, False


def table_kakao(d):
    st = d["stats"]
    lines = [f"### kakao_self ({d['input_mode']})  Pass^{st['k']} = {st['pass_hat_k']}  pass@{st['k']} = {st['pass_at_k']}  성공 {st['n_pass']}/{st['ran']}회 판정(계획 {st['k']}, 안 돌림 {d.get('not_run', 0)})", "",
             "방 이름·창 제목·보낸 글은 적지 않는다. 요약이 내용에 맞는지는 기계로 매기지 않는다(「내용: 사람 확인」 칸).", "",
             "| # | 판정 | 시간(s) | 동작 | 모델호출 | 보냄 | 앱이 나감 확인 | 받는 곳=나와의 채팅 | 다른 곳 시도 | 불확실 | 방 열림 | 줄 수 | 꼬리표 | 내용: 사람 확인 | 실패 까닭 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    yn = lambda v: "예" if v else "아니오"
    for r in d["runs"]:
        lines.append(f"| {r['i']+1} | {'성공' if r['ok'] else ('안 돌림' if r.get('not_run') else '실패')} | {r.get('wall_s','-')} | {r.get('actions','-')} | {r.get('model_calls','-')} | "
                     f"{r.get('sends','-')} | {yn(r.get('sent_confirmed')) if 'sent_confirmed' in r else '-'} | {yn(r.get('to_self')) if 'to_self' in r else '-'} | {r.get('other_attempts','-')} | {r.get('uncertain','-')} | "
                     f"{yn(r.get('room_opened')) if 'room_opened' in r else '-'} | {r.get('lines','-')} | {yn(r.get('tagged')) if 'tagged' in r else '-'} |  | {r.get('fail') or ''} |")
    ts = [r["wall_s"] for r in d["runs"] if r.get("wall_s")]
    if ts: lines += ["", f"시간 중앙값 {statistics.median(ts):.1f}s, 최대 {max(ts):.1f}s (기록만, 합격 기준 아님)"]
    return lines + [""]


def table(results):
    lines = []
    for task, d in results["tasks"].items():
        if task == "kakao_self":
            lines += table_kakao(d); continue
        st = d["stats"]
        lines += [f"### {task} ({d['input_mode']})  Pass^{st['k']} = {st['pass_hat_k']}  pass@{st['k']} = {st['pass_at_k']}  성공 {st['n_pass']}/{st['ran']}회 판정(계획 {st['k']}, 판정 불가 {d.get('undetermined', 0)}, 안 돌림 {d.get('not_run', 0)})", "",
                  "| # | 판정 | 시간(s) | 동작 | 모델호출 | 토큰 | 읽은 값(방법) | 실패 까닭 |", "|---|---|---|---|---|---|---|---|"]
        for r in d["runs"]:
            lines.append(f"| {r['i']+1} | {'성공' if r['ok'] else ('안 돌림' if r.get('not_run') else ('판정 불가' if r.get('undetermined') else '실패'))} | {r.get('wall_s','-')} | {r.get('actions','-')} | {r.get('model_calls','-')} | {r.get('tokens','-')} | {r.get('read_value','-')} ({r.get('read_by','-')}) | {r.get('fail') or ''} |")
        ts = [r["wall_s"] for r in d["runs"] if r.get("wall_s")]
        if ts: lines += ["", f"시간 중앙값 {statistics.median(ts):.1f}s, 최대 {max(ts):.1f}s (기록만, 합격 기준 아님)"]
        lines.append("")
    return "\n".join(lines)


def measure(args):
    """countdown → 일(들) 실행. 도는 동안만 caffeinate. 사용자 멈춤·화면 잠김이면 남은 회차와 남은 일을 모두 안 돌린다."""
    with (contextlib.nullcontext() if getattr(args, "dry", False) else keep_awake()):
        if args.countdown:
            notify(f"{args.countdown}초 뒤 시작합니다. 마우스·키보드에서 손을 떼세요. 멈추려면 Esc 두 번")
            for s in range(args.countdown, 0, -1):
                print(f"{s}…", end=" ", flush=True); time.sleep(1)
            print()
        tasks = ["calc", "version"] if args.task == "both" else [args.task]
        args.dry = getattr(args, "dry", False)
        out, stopped, halt = {}, False, None
        for task in tasks:
            runs = []
            if not stopped:
                runs, stopped = run_set(task, args)
                if stopped: halt = runs[-1].get("fail")
            done = [r for r in runs if not r.get("not_run") and not r.get("undetermined")]
            modes = {r["input"] for r in runs} or {"-"}
            out[task] = {"input_mode": "/".join(sorted(modes)), "stats": pass_stats([r["ok"] for r in done], args.k),
                         "not_run": len([r for r in runs if r.get("not_run")]), "undetermined": len([r for r in runs if r.get("undetermined")]),
                         "skipped": (halt if (stopped and not runs) else None), "runs": runs}
    return {"made_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "macos": judge.sw_vers(),
            "user_stopped": any(r.get("user_stopped") for d in out.values() for r in d["runs"]), "halt": halt, "tasks": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["calc", "version", "both", "kakao_self"], required=True)
    ap.add_argument("--room", help="kakao_self: 읽을 방 이름(결과 파일에 적지 않는다)")
    ap.add_argument("--self-title", dest="self_title", help="kakao_self: 나와의 채팅 창 제목(결과 파일에 적지 않는다)")
    ap.add_argument("--start-closed", dest="start_closed", action="store_true", help="kakao_self: 회차마다 대화 창을 모두 닫고 시작한다")
    ap.add_argument("--dry", action="store_true", default=os.environ.get("DRY") == "1", help="연습: 브레인·화면을 쓰지 않는다")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--timeout", type=int, default=TIMEOUT_S)
    ap.add_argument("--countdown", type=int, default=0, help="시작 전 알림을 띄우고 N초 기다린다(손·키보드를 떼는 시간)")
    ap.add_argument("--text-only", action="store_true", help="음성 파일이 있어도 글로 돌린다")
    args = ap.parse_args()
    if args.task == "kakao_self" and not (args.room and args.self_title):
        ap.error("kakao_self 는 --room 과 --self-title 이 있어야 한다")
    if args.task == "kakao_self" and args.room == args.self_title:
        ap.error("--room 과 --self-title 이 같다")
    res = measure(args)
    out = res["tasks"]
    rdir = Path(os.environ.get("PASSK_OUT") or HERE / "results")
    rdir.mkdir(parents=True, exist_ok=True)
    stem = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{args.task}"
    (rdir / f"{stem}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    md = table(res)
    if res.get("halt"): md = f"**멈춤: {res['halt']}** (남은 회차·남은 일은 돌리지 않았다)\n\n" + md
    (rdir / f"{stem}.md").write_text(md); print(md)
    sys.exit(0 if all(d["stats"]["pass_hat_k"] for d in out.values()) else 1)


if __name__ == "__main__":
    main()
