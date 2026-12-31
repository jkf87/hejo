#!/bin/zsh
# 말 한마디를 해조에 시킨다. 창 숨기기·잠금 확인·되돌리기는 round.sh와 같다.  사용: ask.sh "<지시>"
cd "${0:A:h:h}" || exit 1
S=$PWD/launch/tools; T=$(mktemp -d); [ -n "$1" ] || { echo "지시가 없음"; exit 2; }
chk(){ [ "$(bench/tools/locked)" = unlocked ] || { echo "화면이 잠겨 있거나 알 수 없음. 시작 안 함"; exit 3; }; }
chk
KEEP=($(pgrep -f 'MacOS/Google Chrome --user-data-dir=/private/tmp' || true))
osascript -e 'display notification "20초 뒤 화면을 움직입니다. 마우스·키보드에서 손을 떼 주세요. 멈추려면 Esc 두 번" with title "해조 시험" sound name "Glass"'; sleep 20; chk
trap '$S/tidy show $T/order.json' EXIT INT TERM
$S/tidy hide $T/order.json $KEEP || { echo "숨기기 실패, 시작 안 함"; exit 1; }
swift $S/warp.swift; chk
echo "지시: $1  $(date +%T)"; caffeinate -d -i brain/.venv/bin/hejo run "$1" --timeout ${TMO:-200} < /dev/null; echo "rc $?  $(date +%T)"; ls -dt "${HEJO_RUNS:-$HOME/hejo/runs}"/*/ | head -1
