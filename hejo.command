#!/bin/zsh
# 브레인과 맥 앱을 함께 켠다. 이 창에서 Ctrl+C를 누르면 브레인이 꺼진다.
cd "$(dirname "$0")/brain" || exit 1
( sleep 3; open ../mac/build/hejo.app ) &
exec uv run hejo serve
