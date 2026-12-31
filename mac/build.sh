#!/bin/sh
# hejo.app 묶기: swift build → 번들 → 로컬 인증서 서명.
# 쓰는 법: ./build.sh [release|debug] [출력 폴더, 기본 build]   결과: mac/<출력 폴더>/hejo.app
set -eu
cd "$(dirname "$0")"
conf=${1:-release}
swift build -c "$conf"
bin=$(swift build -c "$conf" --show-bin-path)/hejo
out=${2:-build}
app=$out/hejo.app
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
install -m 644 Resources/Info.plist "$app/Contents/Info.plist"
install -m 755 "$bin" "$app/Contents/MacOS/hejo"
swift scripts/app-icon.swift "$bin" "$app/Contents/Resources/AppIcon.icns"
./scripts/sign-local.sh "$app"
echo "$app"
