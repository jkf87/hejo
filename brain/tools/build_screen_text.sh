#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p build
swiftc -O -module-cache-path "$PWD/build/module-cache" tools/screen_text.swift -o build/screen-text
