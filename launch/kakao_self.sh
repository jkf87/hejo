#!/bin/zsh
# 카카오톡 방 요약 → 나와의 채팅 Pass^k. 잠금 확인·20초 알림·창 숨기기·되돌리기는 parity.sh 와 같다. 도는 동안 caffeinate -disu.
# 창 숨기기에서 카카오톡도 숨긴다(작업이 스스로 연다). 멈추려면 Esc 두 번(브레인이 stopped by user 로 끝내고 남은 회차는 안 돈다).
# 사용: launch/kakao_self.sh --room "<읽을 방>" --self-title "<나와의 채팅 창 제목>" [--k 5]
#       DRY=1 launch/kakao_self.sh --room 가나 --self-title 나   연습: 화면·창·앱·브레인을 건드리지 않고 흐름·표만 만든다
# 보내기는 브레인 run 의 send_only_to 로만 허락한다(그 제목과 글자까지 같을 때만). 다른 곳으로 보내려 하거나
# 보냈는지 불확실하면 passk 가 그 자리에서 전부 멈춘다(rc 6). 두 이름은 결과 파일에 적지 않는다.
# 환경: OUT(결과 폴더) HEJO_RUNS(실행 기록) / 연습용 FAKE_LOCKED FAKE_KAKAO(other:N|uncertain:N|stop:N|fail:N)
R=${0:A:h:h}; S=$R/launch/tools; T=$(mktemp -d)
DRY=${DRY:-0}; K=5; ROOM=; SELF=; CLOSED=()
while (( $# )); do
  case $1 in
    --room) ROOM=$2; shift 2;;
    --self-title) SELF=$2; shift 2;;
    --k) K=$2; shift 2;;
    --start-closed) CLOSED=(--start-closed); shift;;   # 회차마다 대화 창을 모두 닫고 시작
    *) echo "모르는 인자: $1"; exit 2;;
  esac
done
[[ -n $ROOM && -n $SELF ]] || { echo "--room 과 --self-title 이 있어야 한다"; exit 2; }
[[ $K == <1-> ]] || { echo "--k 는 1 이상 정수"; exit 2; }
OUT=${OUT:-$R/runs-kakao/$(date +%Y%m%d-%H%M%S)}
if [ "$DRY" = 1 ]; then RUNS=${HEJO_RUNS:-$T/runs}; else RUNS=${HEJO_RUNS:-$HOME/hejo/runs}; fi
export HEJO_RUNS=$RUNS
mkdir -p "$OUT" "$RUNS"
say(){ echo "$@" | tee -a "$OUT/log.txt"; }
locked(){
  if [ "$DRY" = 1 ]; then echo ${FAKE_LOCKED:-unlocked}; return; fi
  [ -x $R/bench/tools/locked ] || swiftc -O -o $R/bench/tools/locked $R/bench/tools/locked.swift 2>/dev/null
  $R/bench/tools/locked
}
chk(){ [ "$(locked)" = unlocked ] || { say "화면이 잠겨 있거나 알 수 없음. 멈춤"; exit 3; }; }
real(){ if [ "$DRY" = 1 ]; then say "[DRY] $*"; else eval "$@"; fi; }   # 화면·창을 건드리는 일

chk
if [ "$DRY" != 1 ]; then
  python3 $R/launch/ping_app.py >> "$OUT/log.txt" 2>&1 || { say "맥 앱이 답하지 않거나 확인 창이 떠 있음. 시작 안 함"; exit 5; }
fi
KEEP=($(pgrep -f 'MacOS/Google Chrome --user-data-dir=/private/tmp' || true))
real "osascript -e 'display notification \"20초 뒤 카카오톡 시험을 시작합니다. 손을 떼 주세요. 멈추려면 Esc 두 번\" with title \"해조 카톡 시험\" sound name \"Glass\"'; sleep 20"
chk
real "caffeinate -disu -w $$ &"
[ "$DRY" = 1 ] || { trap '$S/tidy show $T/order.json' EXIT INT TERM; }
real "$S/tidy hide $T/order.json $KEEP || { echo '숨기기 실패, 시작 안 함'; exit 1; }"
real "swift $S/warp.swift"
say "### kakao_self k=$K  $(date +%T)"
PASSK_OUT=$OUT python3 $R/bench/passk.py --task kakao_self --room "$ROOM" --self-title "$SELF" --k $K $CLOSED --timeout 700 2>&1 | tee $T/p.txt | tee -a "$OUT/log.txt"
rc=${pipestatus[1]}
grep -q "전부 멈춘다" $T/p.txt && { say "다른 곳으로 보내려 했거나 불확실: 전부 멈춤"; exit 6; }
grep -q "Esc로 멈춤" $T/p.txt && say "사용자가 멈춤. 남은 회차는 안 함"
exit $rc
