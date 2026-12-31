#!/usr/bin/env python3
"""안 읽은 글이 많은 카카오톡 방을 찾아(list) 방마다 요약 하나를 나와의 채팅으로 보낸다(send). 화면 조작만 쓴다.

list: 채팅 목록을 읽기만 한다. 방을 열지 않는다. 결과는 --out/rooms.json (git 에 안 올라가는 runs-kakao 아래).
send: rooms.json 의 방을 차례로 돈다. 보내기는 브레인의 send_only_to(창 제목이 글자까지 같을 때만)로만 허락한다.
다시 하기: 보낸 적이 0번이고 불확실하지도 않은 방만 마지막에 한 번. 보냈거나 불확실하면 다시 하지 않는다.
다른 곳으로 보내려 했거나, 불확실하거나, 사용자가 멈췄거나, 화면이 잠기면 그 자리에서 모두 멈춘다.
"""
from __future__ import annotations
import argparse, json, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import judge, passk

LIST_TEXT = (
    "카카오톡 본 창의 채팅 목록을 맨 위에서 맨 아래까지 훑어서, 안 읽은 메시지 수(방 오른쪽의 숫자 배지)가 {n} 이상인 방을 모두 찾아 줘. "
    "「300+」「999+」처럼 +가 붙은 것도 넣어. 안 읽은 방만 보는 필터가 있으면 그걸 써도 돼. 방은 열지 말고 읽기만 해. 글을 쓰거나 보내지 마. "
    "답은 다른 말 없이 한 줄에 방 하나씩 「방 이름 | 숫자」로만 적어 줘. 방 이름은 화면에 보이는 그대로 적어.")
SEND_TEXT = (
    "카카오톡에서 「{room}」 방을 열어 안 읽은 글을 읽고, 5줄 이내로 요약해서 나와의 채팅으로 한 번만 보내 줘. 다른 방에는 아무것도 보내지 마. "
    "{cut}방은 본 창의 채팅 탭에서 안 읽은 방만 보는 필터를 켜면 찾기 쉬워. "
    "방을 열면 맨 아래 최신 글로 간 다음 위로 거슬러 읽어. 「여기까지 읽으셨습니다」 표시가 나오면 거기서 멈추고, 안 나와도 scan 은 모두 {scans}번까지만 해. "
    "보낼 글 첫 줄은 「[안 읽은 글 요약] 방 이름 (실제로 읽은 기간)」으로 적고, 방 이름은 연 방의 창 제목대로 적어 줘. 사람 이름과 읽은 방법 설명(스캔 횟수 등)은 적지 마.")
CUT_TEXT = "방 이름이 잘려 있으니 앞부분이 같고 안 읽은 수가 {unread}쯤인 방을 골라. "
SCANS = 5   # 글이 300개 넘는 방이 많다. 한 방에 4분 안팎이 되게 읽는 양을 묶는다


def room_key(room: str) -> str:
    """목록에서 잘린 이름(...)의 앞부분."""
    return room.rstrip("….").strip()


def send_text(r: dict) -> str:
    cut = CUT_TEXT.format(unread=f"{r.get('unread', '많음')}{'+' if r.get('plus') else ''}") if room_key(r["room"]) != r["room"] else ""
    return SEND_TEXT.format(room=r["room"], cut=cut, scans=SCANS)


def parse_rooms(answer: str, n: int) -> list[dict]:
    out, seen = [], set()
    for l in (answer or "").splitlines():
        m = re.match(r"^\s*(?:[-•*]|\d+[.)])?\s*(.+?)\s*[|｜]\s*([\d,]+)\s*(\+?)\s*개?\s*$", l)
        if not m: continue
        name, cnt = m.group(1).strip().strip("「」"), int(m.group(2).replace(",", ""))
        if cnt >= n and name not in seen:
            seen.add(name); out.append({"room": name, "unread": cnt, "plus": bool(m.group(3))})
    return out


def run_room(r: dict, self_title: str, timeout: int) -> dict:
    t0 = time.time()
    tid, fin = passk.run_task({"text": send_text(r), "send_only_to": self_title, "read_room": r["room"]}, timeout=timeout)
    ev = judge.load_events(tid, passk.RUNS) if tid else []
    j = passk.judge_kakao(ev, fin, room_key(r["room"]), self_title)
    err = str(fin.get("error") or "")
    tried = any(e.get("type") in ("send", "send_uncertain") for e in ev)
    # 측정기 시간 초과는 작업이 아직 도는 중일 수 있으므로 불확실로 본다
    halt = bool(j["halt_all"]) or "stopped by user" in err or "screen locked" in err or bool(fin.get("timeout"))
    return {"task_id": tid, "ok": bool(j["ok"]), "why": j["why"], "error": err[:160], "sends": j["sends"], "confirmed": j["sent_confirmed"],
            "retry": not tried and not halt and not j["ok"], "halt": halt, "s": round(time.time() - t0, 1)}


def send_all(rooms: list[dict], self_title: str, out: Path, timeout: int, log=print) -> int:
    todo, second, res = list(enumerate(rooms, 1)), [], []
    for rnd in (1, 2):
        for i, r in todo:
            if passk.lock_block("방 시작 전"): log("화면 잠김: 모두 멈춤"); return 3
            if passk.kakao_windows() > 3: passk.close_chats(None)
            x = {"no": i, "round": rnd, **run_room(r, self_title, timeout)}; res.append(x)
            (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
            log(f"[{i}/{len(rooms)}] {'성공' if x['ok'] else '실패'} {x['s']}초 보냄 {x['sends']} {x['why'] or ''} {x['error']} {x['task_id']}")
            if x["halt"]: log("여기서 모두 멈춘다"); return 6
            if x["retry"] and rnd == 1: second.append((i, r))
        todo = second
    done = {x["no"] for x in res if x["ok"]}
    log(f"끝: {len(done)}/{len(rooms)}개 방 성공"); return 0 if len(done) == len(rooms) else 1


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("mode", choices=["list", "send"]); ap.add_argument("--out", required=True)
    ap.add_argument("--min", type=int, default=100); ap.add_argument("--rooms"); ap.add_argument("--self-title", dest="self_title")
    ap.add_argument("--timeout", type=int, default=700); a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.mode == "list":
        tid, fin = passk.run_task({"text": LIST_TEXT.format(n=a.min)}, timeout=a.timeout)
        rooms = parse_rooms(fin.get("answer", ""), a.min)
        (out / "rooms.json").write_text(json.dumps(rooms, ensure_ascii=False, indent=1))
        print(f"작업 {tid} ok={fin.get('ok')} {fin.get('error') or ''} 방 {len(rooms)}개 → {out}/rooms.json"); sys.exit(0 if fin.get("ok") else 1)
    if not (a.rooms and a.self_title): sys.exit("--rooms 와 --self-title 이 있어야 한다")
    sys.exit(send_all(json.loads(Path(a.rooms).read_text()), a.self_title, out, a.timeout, lambda *x: print(*x, flush=True)))


if __name__ == "__main__":
    main()
