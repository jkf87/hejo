#!/bin/sh
# TASK_kormolive 3단계·걸음 겹치기: 나(그림 먼저) T1~T5×3 → 가 T1~T5×1(같은 날 기준) → 겹치기(가 순서) T1~T5×1. 서버는 켜 둔 채로.
# 인자 skipna = 나를 건너뜀(2단계에서 떨어졌을 때)
cd "$(dirname "$0")" || exit 1
R=../results/kormo
mkdir -p "$R/live" || exit 1
U() { perl -e 'alarm 2400; exec @ARGV' uv run --project ../../../brain --with playwright==1.64.0 python kormo_fast.py --settle smart "$@"; }
[ "${1:-}" = skipna ] || U --tag live_na2 --form na2 --reps 3 > "$R"/kormo_live_na2.log 2>&1
U --tag live_ga --reps 2 > "$R"/kormo_live_ga.log 2>&1
U --tag live_raw --raw --reps 1 > "$R"/kormo_live_raw.log 2>&1
U --tag live_ovl --overlap --reps 1 > "$R"/kormo_live_ovl.log 2>&1
echo done > "$R"/live/web_done
