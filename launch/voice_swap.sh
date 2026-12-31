#!/bin/zsh
# voice-share 갈아 끼우기: 머딕과 해조가 받아쓰기 모델 하나를 같이 쓰게 바꾼다.
# 작업반장이 돌린다. 사람이 자리에 있고, 화면이 잠기지 않았고, 측정(KORMo·sol·parity)이 돌지 않을 때.
#
#   DRY=1 launch/voice_swap.sh      바꾸지 않고 할 일만 보여 준다(읽기 검사는 한다)
#   launch/voice_swap.sh            갈아 끼운다. 어느 단계든 실패하면 스스로 되돌린다
#   launch/voice_swap.sh --rollback 마지막 백업으로 되돌린다
#
# 바꾸는 것: ~/Applications/murdic.app, 이 저장소의 mac/build/hejo.app,
#           ~/Library/Application Support/murdic/settings.json("share_engine": true 더함),
#           브레인(../hejo-voice/brain + voice 폴더로 다시 켬, 로그 $LOG)
# 백업: ../hejo-voice/build/voice_swap/<시각>/  (build/ 는 git 이 보지 않는다)
set -u
setopt pipefail 2>/dev/null

DRY=${DRY:-0}
FORCE=${FORCE:-0}                 # 측정이 돌고 있어도 진행(권하지 않음)
WARM_WAIT=${WARM_WAIT:-65}        # 세 번째 받아쓰기 전 쉬는 초(60초 규칙을 넘겨 깨우기를 실제로 돌린다)
HOME_DIR=$HOME
ROOT=${0:A:h:h}
W=${ROOT:h}/hejo-voice
MS=$HOME_DIR/murdic-share
MURDIC_APP=$HOME_DIR/Applications/murdic.app
OSD_APP=$ROOT/mac/build/hejo.app
NEW_MURDIC=$MS/build/unsigned/murdic.app
NEW_OSD=$W/mac/build/hejo.app
SUPPORT="$HOME_DIR/Library/Application Support/murdic"
SETTINGS="$SUPPORT/settings.json"
SOCK="$SUPPORT/engine.sock"
BACKUPS=$W/build/voice_swap
LOG=$HOME_DIR/Library/Logs/hejo-brain.log
PY=/usr/bin/python3
[ -x /opt/homebrew/bin/python3 ] && PY=/opt/homebrew/bin/python3

say_() { print -r -- "[swap $(date +%H:%M:%S)] $*"; }
die() { say_ "실패: $*"; exit 1; }
run() {   # 바꾸는 명령. DRY=1 이면 보여 주기만 한다
    if [ "$DRY" = 1 ]; then print -r -- "  DRY> $*"; return 0; fi
    "$@"
}

murdic_pids() { pgrep -f "$MURDIC_APP/Contents/MacOS/murdic" || true; }
osd_app_pids() { pgrep -f "hejo.app/Contents/MacOS/hejo" || true; }
brain_pids() { pgrep -f "bin/hejo serve" || true; }
engine_pids() { pgrep -f -- "-m dictate .*serve" || true; }

stop_pids() {   # 이름, pid 목록 → TERM, 5초 뒤 남으면 KILL
    local name=$1; shift
    [ $# -eq 0 ] && return 0
    say_ "$name 끄기: $*"
    run kill -TERM "$@" 2>/dev/null || true   # 그사이 스스로 끝났으면 넘어간다
    [ "$DRY" = 1 ] && return 0
    for _ in {1..50}; do
        local left=0
        for p in "$@"; do kill -0 $p 2>/dev/null && left=1; done
        [ $left = 0 ] && return 0
        sleep 0.1
    done
    kill -KILL "$@" 2>/dev/null || true; return 0
}

replace_app() {   # 새 앱 → 자리. 같은 폴더의 임시 자리에 복사한 뒤 바꿔 넣는다
    local src=$1 dst=$2
    run rm -rf "$dst.swap-new"
    run /usr/bin/ditto "$src" "$dst.swap-new" || return 1
    run rm -rf "$dst.swap-old"
    if [ -e "$dst" ]; then run mv "$dst" "$dst.swap-old" || return 1; fi
    run mv "$dst.swap-new" "$dst" || return 1
    run rm -rf "$dst.swap-old"
}

ping_engine() {   # 머딕 엔진 소켓에 ping. 모델 id 를 찍는다
    "$PY" - "$SOCK" <<'EOF'
import json, socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(3)
try:
    s.connect(sys.argv[1]); s.sendall(b'{"op":"ping","id":1}\n'); buf = b""
    while b"\n" not in buf:
        c = s.recv(4096)
        if not c: raise OSError("closed")
        buf += c
    print(json.loads(buf.split(b"\n")[0]).get("model", ""))
except OSError:
    print("")
EOF
}

start_murdic() { run open "$MURDIC_APP"; }
start_brain() {   # $1: 브레인 폴더, $2: voice 폴더
    say_ "브레인 켜기: $1 (voice $2) → $LOG"
    [ "$DRY" = 1 ] && { print -r -- "  DRY> (cd $1 && OSD_VOICE_DIR=$2 nohup uv run hejo serve >> $LOG 2>&1 &)"; return 0; }
    (cd "$1" && OSD_VOICE_DIR="$2" nohup uv run hejo serve >> "$LOG" 2>&1 < /dev/null &)
}
start_osd_app() { run open "$OSD_APP"; }

wait_app_connected() {
    [ "$DRY" = 1 ] && return 0
    for _ in {1..30}; do
        "$PY" "$W/launch/ping_app.py" 2>/dev/null | grep -q "pong ok" && return 0
        sleep 1
    done
    return 1
}

stop_all() {
    stop_pids "해조 앱" $(osd_app_pids)
    stop_pids "브레인" $(brain_pids)
    stop_pids "머딕" $(murdic_pids)
    # 머딕 엔진은 stdin 이 닫히면 스스로 끝난다. 남은 엔진(브레인이 띄운 것 포함)만 정리
    [ "$DRY" = 1 ] || sleep 1
    stop_pids "남은 받아쓰기 엔진" $(engine_pids)
}

# ---------- 되돌리기 ----------
rollback() {
    local bk=${1:-}
    if [ -z "$bk" ]; then local all=("$BACKUPS"/*(N/)); bk=${all[-1]:-}; fi
    bk=${bk%/}
    [ -n "$bk" ] && [ -d "$bk" ] || die "백업이 없다: $BACKUPS"
    say_ "되돌리기: $bk"
    stop_all
    [ -d "$bk/murdic.app" ] && replace_app "$bk/murdic.app" "$MURDIC_APP"
    [ -d "$bk/hejo.app" ] && replace_app "$bk/hejo.app" "$OSD_APP"
    if [ -f "$bk/settings.json" ]; then run cp -p "$bk/settings.json" "$SETTINGS"
    elif [ -f "$bk/settings.absent" ]; then run rm -f "$SETTINGS"; fi
    [ -f "$bk/support.mode" ] && run chmod "$(cat "$bk/support.mode")" "$SUPPORT"
    run rm -f "$SOCK"
    start_murdic
    [ "$DRY" = 1 ] || sleep 3
    start_brain "$ROOT/brain" "$ROOT/voice"
    [ "$DRY" = 1 ] || sleep 3
    start_osd_app
    wait_app_connected && say_ "되돌림: 앱이 브레인에 붙음" || say_ "되돌림: 앱 연결을 확인하지 못함(손으로 확인)"
    say_ "원래 브레인은 herdr 패인(wG:p2X)에서 돌았다. 패인에서 다시 켜려면: 위 브레인을 끄고 launch/brain.sh"
}

if [ "${1:-}" = "--rollback" ]; then rollback "${2:-}"; exit 0; fi

# ---------- 0. 미리 보기(아무것도 바꾸지 않음) ----------
T0=$(date +%s)
say_ "0. 미리 보기 (DRY=$DRY)"
[ -d "$NEW_MURDIC" ] || die "새 머딕 앱이 없다: $NEW_MURDIC"
[ "$NEW_OSD" -ef "$OSD_APP" ] && die "새 앱과 현재 앱의 경로가 같습니다. 교체할 앱이 있는 저장소에서 실행하세요."
[ -d "$NEW_OSD" ] || die "새 해조 앱이 없다: $NEW_OSD"
[ -d "$MURDIC_APP" ] || die "지금 머딕 앱이 없다: $MURDIC_APP"
[ -d "$OSD_APP" ] || die "지금 해조 앱이 없다: $OSD_APP"
grep -q "def warm" "$NEW_MURDIC/Contents/Resources/dictate/backend.py" || die "새 머딕 앱에 warm 이 없다"
[ -f "$NEW_MURDIC/Contents/Resources/dictate/share.py" ] || die "새 머딕 앱에 share.py 가 없다"
want_osd=$(codesign -dr - "$OSD_APP" 2>&1 | grep designated)
have_osd=$(codesign -dr - "$NEW_OSD" 2>&1 | grep designated)
[ "$want_osd" = "$have_osd" ] || die "해조 서명 요건이 다르다: $have_osd"
codesign --verify --strict "$NEW_OSD" || die "새 해조 앱 서명 검사 실패"
want_md=$(codesign -dr - "$MURDIC_APP" 2>&1 | grep designated)
say_ "서명 요건(지금 머딕): $want_md"
if [ "$FORCE" != 1 ] && pgrep -f "kormo_run.py|sol_run.py|parity" >/dev/null; then
    die "측정이 돌고 있다(kormo_run/sol_run/parity). 끝난 뒤 돌리거나 FORCE=1"
fi
busy=$("$PY" - <<'EOF'
import json, pathlib, socket
p = pathlib.Path.home() / "Library/Application Support/hejo/agent.sock"
try:
    s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(str(p))
    s.sendall(b'{"type":"hello","role":"control","v":1}\n{"type":"ping"}\n'); buf = b""
    while True:
        c = s.recv(65536)
        if not c:
            break
        buf += c
        for line in buf.split(b"\n")[:-1]:
            m = json.loads(line or b"{}")
            if m.get("type") == "pong":
                print("busy" if m.get("task") or m.get("busy") or m.get("confirm") else "idle")
                raise SystemExit
except OSError:
    print("no-brain")
EOF
)
say_ "브레인: $busy"
[ "$busy" = busy ] && die "해조가 작업 중이거나 확인 창이 떠 있다"
say_ "지금: 머딕 $(murdic_pids | tr '\n' ' ')· 앱 $(osd_app_pids | tr '\n' ' ')· 브레인 $(brain_pids | tr '\n' ' ')· 엔진 $(engine_pids | tr '\n' ' ')"
"$PY" - <<'EOF'
import subprocess
out = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True).stdout.strip()
print("  메모리:", out)
EOF

# ---------- 1. 머딕 서명(로그인 키체인이 열려 있어야 한다) ----------
SIGNED=$MS/build/signed/murdic.app
say_ "1. 머딕 서명 → $SIGNED"
run rm -rf "$SIGNED"
run mkdir -p "$MS/build/signed"
run /usr/bin/ditto "$NEW_MURDIC" "$SIGNED"
if [ "$DRY" != 1 ]; then
    "$MS/scripts/sign-local" "$SIGNED" "$MURDIC_APP" || die "머딕 서명 실패(로그인 키체인이 잠겼으면 Terminal 에서 다시: 아무것도 바꾸지 않았다)"
    have_md=$(codesign -dr - "$SIGNED" 2>&1 | grep designated)
    [ "$want_md" = "$have_md" ] || die "머딕 서명 요건이 다르다: $have_md (아무것도 바꾸지 않았다)"
else
    print -r -- "  DRY> $MS/scripts/sign-local $SIGNED $MURDIC_APP  (요건이 '$want_md' 와 같아야 진행)"
fi

# ---------- 2. 백업 ----------
BK=$BACKUPS/$(date +%Y%m%d-%H%M%S)
say_ "2. 백업 → $BK"
run mkdir -p "$BK"
run /usr/bin/ditto "$MURDIC_APP" "$BK/murdic.app"
run /usr/bin/ditto "$OSD_APP" "$BK/hejo.app"
if [ -f "$SETTINGS" ]; then run cp -p "$SETTINGS" "$BK/settings.json"; else run touch "$BK/settings.absent"; fi
if [ "$DRY" = 1 ]; then print -r -- "  DRY> stat 모드 → $BK/support.mode"; else stat -f %Lp "$SUPPORT" > "$BK/support.mode"; fi

# 여기서부터 실패하면 스스로 되돌린다
fail() {
    trap - ERR
    say_ "중간 실패(줄 ${1:-?}) → 되돌림"
    rollback "$BK"
    exit 1
}
[ "$DRY" != 1 ] && trap 'fail $LINENO' ERR

# ---------- 3. 끄고 넣기 ----------
say_ "3. 끄기 → 새 앱 넣기 → share_engine 켜기"
stop_all
[ -n "$(engine_pids)" ] && [ "$DRY" != 1 ] && false   # 받아쓰기 엔진이 남아 있으면 실패
replace_app "$SIGNED" "$MURDIC_APP"
replace_app "$NEW_OSD" "$OSD_APP"
if [ "$DRY" = 1 ]; then
    print -r -- "  DRY> settings.json 에 \"share_engine\": true 더함 (다른 값은 그대로)"
else
    "$PY" - "$SETTINGS" <<'EOF'
import json, os, sys
p = sys.argv[1]
try:
    d = json.load(open(p))
    d = d if isinstance(d, dict) else {}
except (OSError, ValueError):
    d = {}
d["share_engine"] = True
tmp = p + ".tmp"
open(tmp, "w").write(json.dumps(d, ensure_ascii=False) + "\n")
os.replace(tmp, p)
EOF
fi

# ---------- 4. 다시 켜기 ----------
say_ "4. 머딕 켜기 → 엔진 소켓 기다림(모델 로드, 최대 240초)"
start_murdic
if [ "$DRY" != 1 ]; then
    model=""
    for _ in {1..240}; do
        model=$(ping_engine)
        [ -n "$model" ] && break
        sleep 1
    done
    [ "$model" = "cohere2_ko" ]
    [ "$(stat -f %Lp "$SOCK")" = 600 ] && [ "$(stat -f %Lp "$SUPPORT")" = 700 ]
    say_ "엔진 소켓: 모델 $model, 권한 600/700"
fi
start_brain "$W/brain" "$W/voice"
[ "$DRY" = 1 ] || sleep 4
start_osd_app
wait_app_connected
say_ "앱이 브레인에 붙음"

# ---------- 5. 권한 확인 ----------
say_ "5. 권한 확인"
if [ "$DRY" != 1 ]; then
    sleep 2
    /usr/bin/log show --last 5m --style compact --predicate 'subsystem == "local.murmur.dictate"' 2>/dev/null | grep "Engine ready" | tail -1
    /usr/bin/log show --last 5m --style compact --predicate 'subsystem == "local.murmur.dictate"' 2>/dev/null | grep "Engine ready" | tail -1 \
        | grep -q "Microphone authorized: true. Accessibility trusted: true"
    tail -n 40 "$HOME_DIR/Library/Application Support/hejo/app.log" 2>/dev/null | grep -E "권한|permission" | tail -3 || true
fi

# ---------- 6. 실제 받아쓰기 3번(합성 음성, 머딕 소켓 길) ----------
say_ "6. 받아쓰기: 처음 · 바로 뒤 · ${WARM_WAIT}초 쉬고 깨운 뒤"
if [ "$DRY" = 1 ]; then
    print -r -- "  DRY> say -v Yuna → 16kHz WAV(길이·최댓값 검사) → voice.transcribe ×2 → ${WARM_WAIT}초 → talk_down → transcribe"
else
    "$PY" - "$W/voice" "$WARM_WAIT" <<'EOF'
import json, pathlib, subprocess, sys, tempfile, time
sys.path.insert(0, sys.argv[1])
import hejo_voice as V
d = pathlib.Path(tempfile.mkdtemp(prefix="vswap"))
aiff, wav = d / "s.aiff", d / "s.wav"
subprocess.run(["say", "-v", "Yuna", "-o", str(aiff), "계산기를 열어서 백이십삼 곱하기 사십오를 계산해 줘"], check=True)
subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)], check=True)
info = V.check_wav(wav)
assert info["seconds"] > 1.0 and info["peak"] > 0.05, info
t = V.Transcriber()
rows = []
for name in ("first", "right_after"):
    r = t.transcribe(wav)
    rows.append((name, r["via"], r["ms"], "계산기" in r["text"]))
time.sleep(float(sys.argv[2]))
w0 = time.perf_counter(); warmed = t.warm(); wms = round((time.perf_counter() - w0) * 1000)
r = t.transcribe(wav)
rows.append(("after_warm", r["via"], r["ms"], "계산기" in r["text"]))
for row in rows:
    print("  ", json.dumps(dict(zip(("run", "via", "ms", "keyword"), row))))
print("   warm:", warmed, wms, "ms")
assert all(v == "shared" and ok for _, v, _, ok in rows), rows
assert warmed == "shared", warmed
assert t.proc is None
EOF
fi

# ---------- 7. 모델 프로세스 하나·메모리 ----------
say_ "7. 받아쓰기 엔진 수와 메모리"
if [ "$DRY" != 1 ]; then
    n=$(engine_pids | wc -l | tr -d ' ')
    ps -o pid,rss,command -p $(engine_pids | tr '\n' ',' | sed 's/,$//') | cut -c1-120
    [ "$n" = 1 ]
    sysctl vm.swapusage
    trap - ERR
fi
say_ "끝: $(( $(date +%s) - T0 ))초. 되돌리기: $0 --rollback $BK"
