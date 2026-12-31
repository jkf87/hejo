#!/bin/sh
# FIX_kormolive_1: 가짜 앱 + 진짜 브레인. 이름 확인 켬 T1~T5×2 → 말하기(도중 받아쓰기 있음·없음) T1·T4·T5×1
cd "$(dirname "$0")" || exit 1
R=../results/kormo/live_app
mkdir -p "$R" || exit 1
U() { perl -e 'alarm 4000; exec @ARGV' uv run --project ../../../brain --with playwright==1.64.0 python live_app.py "$@"; }
U run --tag nc --reps 2 > "$R"/nc.log 2>&1
U talk --tag talk_partial --tasks T1,T4,T5 > "$R"/talk_partial.log 2>&1
U talk --tag talk_plain --tasks T1,T4,T5 --no-partial > "$R"/talk_plain.log 2>&1
echo done > "$R"/done
