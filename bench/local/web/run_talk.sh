#!/bin/sh
cd "$(dirname "$0")" || exit 1
R=../results/kormo/live_app
mkdir -p "$R" || exit 1
U() { perl -e 'alarm 3000; exec @ARGV' uv run --project ../../../brain --with playwright==1.64.0 python live_app.py "$@"; }
U talk --tag talk_partial --tasks T1,T4,T5 > "$R"/talk_partial.log 2>&1
U talk --tag talk_plain --tasks T1,T4,T5 --no-partial > "$R"/talk_plain.log 2>&1
echo done > "$R"/talk_done
