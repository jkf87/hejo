#!/bin/zsh
cd "${0:A:h:h}" || exit 1
S=$PWD/launch/tools; T=$(mktemp -d)
MODE=${1:-calc}   # calc | version | both (버전은 이름·일련번호 화면이 나가므로 기본에서 뺌)
[[ $MODE == (calc|version|both) ]] || { echo "모르는 이름: $MODE"; exit 2; }
chk(){ [ "$(bench/tools/locked)" = unlocked ] || { echo "화면이 잠겨 있거나 알 수 없음. 시작 안 함"; exit 3; }; }
chk
KEEP=($(pgrep -f 'MacOS/Google Chrome --user-data-dir=/private/tmp' || true)); echo "다른 세션 크롬 pid: $KEEP"
osascript -e 'display notification "20초 뒤 화면을 움직입니다. 마우스·키보드에서 손을 떼 주세요. 멈추려면 Esc 두 번" with title "해조 시험" sound name "Glass"'; sleep 12; chk
trap '[ -n "$B" ] && kill $B 2>/dev/null; $S/tidy show $T/order.json' EXIT INT TERM
$S/tidy hide $T/order.json $KEEP || { echo "숨기기 실패, 시작 안 함"; exit 1; }
swift $S/warp.swift
echo "### 1부 보통 $(date +%T)"; python3 bench/passk.py --task $MODE --k 1 --countdown 8 < /dev/null > $T/p1.txt 2>&1; grep -E "^\| 1|^\[|성공|실패" $T/p1.txt
grep -q "멈춤" $T/p1.txt && { echo "사용자가 멈춤. 2부 안 함"; exit 0; }
chk; osascript -e 'tell application "Calculator" to quit'; sleep 1
echo "### 2부 계산기를 위 모니터에 $(date +%T)"; swift $S/warp.swift; $S/blank 100 -500 200 & B=$!; sleep 1.5
python3 bench/passk.py --task calc --k 1 --countdown 3 < /dev/null > $T/p2.txt 2>&1; grep -E "^\| 1|^\[|성공|실패" $T/p2.txt
echo "계산기 창 위치:"; $S/tidy list | grep 계산기; echo "끝 $(date +%T)"
