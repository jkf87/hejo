#!/bin/zsh
cd "$(dirname "$0")/../brain" || exit 1
exec uv run hejo serve
