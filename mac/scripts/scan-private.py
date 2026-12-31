#!/usr/bin/env python3
"""앱 묶음(또는 DMG를 붙인 폴더)에서 개인 정보를 훑는다: 사용자 이름, 홈 경로, 이메일, 기기 이름·주소, 실행 기록.

    python3 mac/scripts/scan-private.py <hejo.app 또는 폴더> [--dmg <x.dmg>]

모든 파일을 바이트로 읽어(압축 안 된 그대로) 찾는다. Mach-O·.so 도 같이 본다.
찾을 말은 이 맥에서 모은다(사용자 이름, 홈, git 이메일·이름, 컴퓨터 이름, 로컬 IP). 결과에는 찾은 말을 찍지 않고 종류와 파일만 찍는다.
"""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
from pathlib import Path

# 화면 예시로 쓴 주소(셋업의 자리 글). 실제 기기 주소가 아니다.
ALLOWED = [b"192.168.0.10"]


def sh(*c) -> str:
    try:
        return subprocess.run(c, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def needles() -> dict[str, list[bytes]]:
    home = str(Path.home())
    user = os.environ.get("USER") or Path.home().name
    n: dict[str, list[bytes]] = {
        "홈 경로": [home.encode()],
        "사용자 이름": [user.encode()],
        "git 이메일": [e.encode() for e in {sh("git", "config", "--global", "user.email")} if e],
        "git 이름": [e.encode() for e in {sh("git", "config", "--global", "user.name")} if e and len(e) >= 4],
        "컴퓨터 이름": [e.encode() for e in {sh("scutil", "--get", "ComputerName"), sh("scutil", "--get", "LocalHostName"),
                                          socket.gethostname()} if e and len(e) >= 4],
    }
    ips = set(re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", sh("ifconfig"))) - {"127.0.0.1"}
    n["기기 IP"] = [i.encode() for i in ips]
    return n


EMAIL = re.compile(rb"[A-Za-z0-9._%+-]{2,}@[A-Za-z0-9-]+\.(?:com|net|org|io|kr|ai|dev|me)\b")
LOGNAMES = re.compile(r"(\.log$|^runs$|app_test|\.jsonl$|history)")


def scan(root: Path) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    nd = needles()
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if LOGNAMES.search(p.name):
            found.append(("실행 기록처럼 보이는 파일", rel))
        if not p.is_file() or p.is_symlink():
            continue
        data = p.read_bytes()
        for kind, words in nd.items():
            for w in words:
                if w and w in data:
                    found.append((kind, rel))
        for m in set(EMAIL.findall(data)):
            if not any(a in m for a in ALLOWED):
                found.append((f"이메일 꼴({m[-12:].decode(errors='replace')} 로 끝남)", rel))
    return found


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__); return 2
    roots = [Path(sys.argv[1])]
    mount = None
    if "--dmg" in sys.argv:
        dmg = sys.argv[sys.argv.index("--dmg") + 1]
        out = sh("hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", dmg)
        mount = next((l.split("\t")[-1] for l in out.splitlines() if "/Volumes/" in l), None)
        if mount:
            roots.append(Path(mount))
    try:
        total = 0
        for r in roots:
            f = scan(r)
            files = sum(1 for p in r.rglob("*") if p.is_file())
            print(f"[{r.name}] 파일 {files}개 훑음, 걸린 것 {len(f)}개")
            kinds: dict[str, list[str]] = {}
            for k, rel in f:
                kinds.setdefault(k, []).append(rel)
            for k, rels in kinds.items():
                print(f"  {k}: {len(rels)}곳 — " + ", ".join(rels[:6]) + (" …" if len(rels) > 6 else ""))
            total += len(f)
        return 0 if total == 0 else 1
    finally:
        if mount:
            sh("hdiutil", "detach", mount, "-quiet")


if __name__ == "__main__":
    sys.exit(main())
