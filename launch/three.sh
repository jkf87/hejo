#!/bin/zsh
# 글쓰기 → 123×45 → 사용자 지시(웹). 창은 한 번만 숨기고 끝나면 되돌린다. 멈춤(Esc 두 번)이면 뒤는 안 한다.
cd "${0:A:h:h}" || exit 1
S=$PWD/launch/tools; T=$(mktemp -d); W="$1"; [ -n "$W" ] || { echo "지시가 없음"; exit 2; }
chk(){ [ "$(bench/tools/locked)" = unlocked ] || { echo "화면이 잠겨 있거나 알 수 없음. 멈춤"; exit 3; }; }
one(){ chk; swift $S/warp.swift; echo "### 지시: $1  $(date +%T)"; brain/.venv/bin/hejo run "$1" --timeout 200 < /dev/null | tee $T/o.txt; echo "끝 $(date +%T)  $(ls -dt "${HEJO_RUNS:-$HOME/hejo/runs}"/*/ | head -1)"; grep -q "stopped by" $T/o.txt && { echo "멈춤. 뒤는 안 함"; exit 0; }; return 0; }
chk; KEEP=($(pgrep -f 'MacOS/Google Chrome --user-data-dir=/private/tmp' || true))
osascript -e 'display notification "20초 뒤 화면을 움직입니다. 약 6~8분. 손을 떼 주세요. 멈추려면 Esc 두 번" with title "해조 시험" sound name "Glass"'; sleep 20; chk
caffeinate -d -i -w $$ &
trap '$S/tidy show $T/order.json' EXIT INT TERM
$S/tidy hide $T/order.json $KEEP || { echo "숨기기 실패, 시작 안 함"; exit 1; }
one "텍스트 편집기에서 새 문서 열고 오늘 할 일 세 줄 써 줘"
chk; echo "### 123×45  $(date +%T)"; python3 bench/passk.py --task calc --k 1 --countdown 3 < /dev/null > $T/p.txt 2>&1; grep -E "^\| 1|^\[|성공|실패" $T/p.txt; ls -dt "${HEJO_RUNS:-$HOME/hejo/runs}"/*/ | head -2
grep -q "멈춤" $T/p.txt && { echo "사용자가 멈춤. 뒤는 안 함"; exit 0; }
one "$W"
