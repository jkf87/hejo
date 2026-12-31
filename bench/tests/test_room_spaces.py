"""읽을 방 이름의 빈칸 종류가 달라도 같은 방으로 본다. 받는 곳은 글자까지 같아야 한다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import passk

NB = "\u00a0"
def ev(room, to): return [{"type": "front_title", "title": room}, {"type": "send", "sent": True, "send_to": to, "lines": 3, "chars": 30, "tagged": True, "match": True}]
fin = {"ok": True}
assert passk.judge_kakao(ev(f"가{NB}나", "나 방"), fin, "가 나", "나 방")["ok"]
assert not passk.judge_kakao(ev("다른 방", "나 방"), fin, "가 나", "나 방")["ok"]
assert not passk.judge_kakao(ev(f"가{NB}나", f"나{NB}방"), fin, "가 나", "나 방")["ok"]   # 받는 곳은 느슨하게 보지 않는다
print("PASS")
