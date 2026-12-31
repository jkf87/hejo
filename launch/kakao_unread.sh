#!/bin/zsh
# 안 읽은 글이 많은 카카오톡 방 찾기·요약 보내기. 잠금 확인·20초 알림·창 숨기기·되돌리기는 kakao_self.sh 와 같다.
# 사용: launch/kakao_unread.sh list [--min 100]
#       launch/kakao_unread.sh send --rooms <rooms.json> --self-title "<나와의 채팅 창 제목>"
R=${0:A:h:h}; S=$R/launch/tools; T=$(mktemp -d); OUT=${OUT:-$R/runs-kakao/unread-$(date +%Y%m%d-%H%M%S)}; mkdir -p "$OUT"
chk(){ [ "$($R/bench/tools/locked)" = unlocked ] || { echo "화면이 잠겨 있거나 알 수 없음. 멈춤"; exit 3; }; }
chk; python3 $R/launch/ping_app.py || { echo "맥 앱이 답하지 않거나 확인 창이 떠 있음. 시작 안 함"; exit 5; }
KEEP=($(pgrep -f 'MacOS/Google Chrome --user-data-dir=/private/tmp' || true))
osascript -e 'display notification "20초 뒤 카카오톡 요약을 시작합니다. 손을 떼 주세요. 멈추려면 Esc 두 번" with title "해조" sound name "Glass"'; sleep 20; chk
caffeinate -disu -w $$ &
trap '$S/tidy show $T/order.json' EXIT INT TERM
$S/tidy hide $T/order.json $KEEP || { echo "숨기기 실패, 시작 안 함"; exit 1; }
swift $S/warp.swift
echo "### $1 $(date +%T)"; python3 $R/bench/kakao_unread.py "$@" --out "$OUT" 2>&1 | tee "$OUT/log.txt"; exit ${pipestatus[1]}
