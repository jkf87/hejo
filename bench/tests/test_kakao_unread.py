"""안 읽은 방 요약: 두 번 보내는 길이 없는지, 멈춰야 할 때 멈추는지. 브레인·화면을 쓰지 않는다."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kakao_unread as k, passk, judge

SELF = "나 방"
OPEN = {"type": "front_title", "title": "가"}
SENT = {"type": "send", "sent": True, "send_to": SELF, "lines": 3, "chars": 30, "tagged": True, "match": True}
def play(script):
    """script: 방 이름 → 회차별 (events, fin). 돌린 순서를 돌려준다."""
    calls, store = [], {}
    def run_task(p, timeout=0):
        r = p["read_room"]; assert p["send_only_to"] == SELF
        n = calls.count(r); calls.append(r); ev, fin = script[r][n]; store[f"{r}{n}"] = ev; return f"{r}{n}", fin
    passk.run_task = run_task; judge.load_events = lambda t, d: store[t]
    passk.kakao_windows = lambda: 1; passk.lock_block = lambda w: None
    rc = k.send_all([{"room": r} for r in script], SELF, Path(tempfile.mkdtemp()), 5, lambda *a: None); return rc, calls

ok = ([OPEN, SENT], {"ok": True})
rooms = lambda *n: [{**OPEN, "title": x} for x in n]
assert play({"가": [ok]}) == (0, ["가"])
# 보낸 적 0번인 실패만 마지막에 한 번 더
none = ([OPEN], {"ok": False, "error": "limit: time"})
assert play({"가": [none, ok], "나": [(rooms("나") + [SENT], {"ok": True})]}) == (0, ["가", "나", "가"])
assert play({"가": [none, none]}) == (1, ["가", "가"])
# 보냈지만 끝을 못 맺음 → 다시 하지 않는다
assert play({"가": [([OPEN, SENT], {"ok": False, "error": "limit: time"})]}) == (1, ["가"])
# 불확실, 측정기 시간 초과, 사용자 멈춤, 다른 곳 → 모두 멈춤(다음 방도 안 함)
for ev, fin in [([OPEN, {"type": "send_uncertain"}], {"ok": False, "error": "send uncertain"}),
                ([OPEN], {"ok": False, "error": "측정기 시간 초과", "timeout": True}),
                ([OPEN], {"ok": False, "error": "stopped by user"}),
                ([OPEN, {"type": "send_refused", "why": "not the allowed target", "send_to": "가"}], {"ok": False, "error": "send refused"})]:
    assert play({"가": [(ev, fin)], "나": [ok]}) == (6, ["가"]), fin
got = k.parse_rooms("- 가 나 | 120\n2) 다 | 999+\n라 | 99\n가 나 | 120\n마 | 1,024개\n설명 줄", 100)
assert [(g["room"], g["unread"], g["plus"]) for g in got] == [("가 나", 120, False), ("다", 999, True), ("마", 1024, False)], got
assert k.room_key("인공 연구...") == "인공 연구" and "앞부분이 같고 안 읽은 수가 300+" in k.send_text({"room": "인공 연구...", "unread": 300, "plus": True})
assert "잘려" not in k.send_text({"room": "가 나", "unread": 120})
print("PASS")
