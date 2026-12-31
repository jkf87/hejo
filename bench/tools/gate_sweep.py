"""안전 관문 오인 찾기: 실행 기록 plan 의 label 과 맥 기본 앱 메뉴 이름을 관문에 넣어 걸리는 것만 표로 낸다.

사용: python3 bench/tools/gate_sweep.py [runs 폴더] > 표.md
카카오톡 실행(20261227-110848-c1a4)은 열지 않는다. 결과 표는 레포에 올리지 않는다(label 에 파일 이름이 섞일 수 있다).
"""
import collections, json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "brain/src"))
from hejo import safety  # noqa: E402

SKIP = {"20261227-110848-c1a4"}
MENUS = ["파일", "편집", "보기", "포맷", "윈도우", "도움말", "이동", "기록", "책갈피", "사운드",
         "File", "Edit", "View", "Format", "Window", "Help", "Go", "History", "Bookmarks", "Shapes",
         "새로운 문서", "열기", "최근 항목 열기", "저장", "복제", "이름 변경", "이동 위치", "프린트", "닫기", "실행 취소",
         "잘라내기", "복사하기", "붙여넣기", "모두 선택", "찾기", "서체", "텍스트", "일반 텍스트로 만들기", "환경설정", "설정",
         "새로운 탭", "새로운 윈도우", "가져오기", "내보내기", "PDF로 내보내기", "공유", "보내기", "삭제", "휴지통으로 이동",
         "휴지통 비우기", "디스크 포맷", "지우기", "Erase", "Move to Trash", "Export as PDF…", "Share", "Print…"]
# 원래 걸려야 하는 것(빠지면 안 됨)
MUST = {"보내기", "삭제", "휴지통으로 이동", "휴지통 비우기", "디스크 포맷", "지우기", "Erase", "Move to Trash", "공유", "Share"}

runs = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path.home() / "hejo/runs")
seen = collections.OrderedDict()
for ev in sorted(runs.glob("*/events.jsonl")):
    if ev.parent.name in SKIP:
        continue
    for line in ev.open(encoding="utf-8"):
        e = json.loads(line)
        if e.get("type") != "plan" or not isinstance(e.get("items"), list):
            continue
        for it, lab in zip(e["items"], e.get("labels") or []):
            if isinstance(it, dict):
                seen.setdefault((it.get("op"), lab), (ev.parent.name, it))
n_run = len(seen)
for m in MENUS:
    seen.setdefault(("click", m), ("menu", {"op": "click", "x": 100, "y": 120, "button": "left", "count": 1}))

print(f"label {n_run}개(기록) + 메뉴 이름 {len(MENUS)}개\n")
print("| 출처 | op | label | 걸림(막대 아래) | 걸림(막대 안 y=11) |\n|---|---|---|---|---|")
miss = []
for (op, lab), (src, it) in seen.items():
    below = safety.check({**it, "y": 120} if op == "click" else it, lab, menubar=23)
    top = safety.check({**it, "y": 11}, lab, menubar=23) if op == "click" else "-"
    if src == "menu" and lab in MUST and not below:
        miss.append(lab)
    if below or (top and top != "-"):
        print(f"| {src} | {op} | {lab} | {below or ''} | {top or ''} |")
print(f"\n빠진 필수 항목: {miss or '없음'}")
