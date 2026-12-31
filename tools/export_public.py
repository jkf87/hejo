#!/usr/bin/env python3
"""git ls-files에 있는 작업 트리를 새 폴더에 복사한다. Git 기록과 내부 자료는 제외한다."""
from __future__ import annotations

import argparse
import os
import re
import stat
import subprocess
import unicodedata
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORDS = Path(os.environ.get("HEJO_PRIVATE_WORDS", "~/openskydive/private_words.txt")).expanduser()

# 기기 이름이 디렉터리 이름인 도구는 상위 경로와 용도로 구분한다.
EXCLUDE = (
    ".git/*", ".env", ".env.*", "private_words.txt", "AGENTS.md", "SKILL.md",
    ".agents/*", ".claude/*", ".codex/*", "seed/*", "SEED.md", "go_*.sh",
    "design/*", "docs/architecture.*", "docs/render.sh", "name_inventory.tsv", "FORMAT_kormo.md", "docs/codex_terms_notes.md",
    "docs/evidence_*", "docs/*_observed.md", "docs/labels/*",
    "runs/*", "runs-*/*", "launch/parity.sh", "launch/parity_report.py",
    "brain/tests/fixtures/calc_*.jpg", "bench/tests/fixtures/*",
    "bench/box/out/*", "bench/winbox/*.png", "bench/winlook/*.png",
    "bench/namecheck/sample*", "bench/namecheck/selftest_out.txt",
    "launch/local_*.sh",
    "bench/local/holo/*", "bench/local/results/*", "bench/local/web/RESULTS.md",
    "bench/local/web/run_last.sh", "bench/local/web/loop_replay_out.md", "bench/export.py",
    "voice/bench/results/*", "win/bench/*voice/*", "win/bench/nano/res/*",
    "win/bench/speech/*.wav", "win/bench/speech/cpu_*.json",
)


def excluded(rel: str) -> bool:
    if rel.startswith("local/") and not rel.startswith("local/prompts/"):
        return True
    if re.search(r"(^|/)(?:(?:TASK|FIX|NOTE|REPORT|GOAL|HANDOFF)_.*|AGENTS|SKILL|SEED)\.md$", rel, re.I):
        return True
    return any(fnmatchcase(rel, pattern) for pattern in EXCLUDE)


OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
PATTERNS = {
    "홈 경로": re.compile(r"(?:/(?:users|home)/|[a-z]:[\\/]+users[\\/]+)[^\s/\"'\\]+", re.I),
    "이메일": re.compile(r"[a-z0-9._%+\-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b", re.I),
    "전화번호": re.compile(r"(?<![\w.])(?:(?:\+82[ .-]?|0)(?:1[016789]|2|[3-6][1-5]|70)[ .-]?\d{3,4}[ .-]?\d{4}|\+\d{1,3}[ .-]\d{2,3}[ .-]\d{3,4}[ .-]\d{4})(?!\d)"),
    "내부 주소": re.compile(r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))"
                          rf"\.{OCTET}\.{OCTET}(?![\d.])|\b[\w.-]+\.ts\.net\b|\bf[cd][0-9a-f]{{2}}:(?:[a-f0-9]{{0,4}}:){{2,}}[a-f0-9]*", re.I),
    "키 또는 토큰": re.compile(
        r"(?<![a-z0-9])(?:(?:sk-|gh[pousr]_|github_pat_|hf_|xox[baprs]-|AIza|glpat-)[\w-]{16,}|"
        r"(?:AKIA|ASIA)[0-9A-Z]{16}|eyJ[\w-]{12,}\.[\w-]{8,}\.[\w-]{8,})|"
        r"-----BEGIN (?:\w+ )?PRIVATE KEY-----|"
        r"\b(?:bearer\s+|(?:[\w-]*(?:api[_-]?key|token|secret|password))[\"']?\s*[:=]\s*[\"']?)[a-z0-9_.+/=-]{20,}", re.I),
}


def normalize(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def private_words() -> tuple[str, ...]:
    if not WORDS.is_file():
        raise SystemExit("외부 검사 목록 private_words.txt가 없습니다.")
    words = tuple(normalize(w.strip()) for w in WORDS.read_text(encoding="utf-8-sig").splitlines() if w.strip())
    if not words:
        raise SystemExit("외부 검사 목록이 비어 있습니다.")
    return words


def examples_removed(rel: str, text: str) -> str:
    # 맥 셋업의 고정 예시와 자체 시험에만 허용한다. 다른 파일의 같은 값도 검출한다.
    if rel in ("mac/Sources/hejo/Setup.swift", "mac/Sources/hejo/SetupUI.swift"):
        return re.sub(r'http://192\.168\.0\.10:8080/v1(?=")', "", text)
    if rel == "mac/scripts/scan-private.py":
        return re.sub(r'(?m)^ALLOWED = \[b"192\.168\.0\.10"\]$', "", text)
    if rel.startswith("tools/licenses_extra/windowsdesktop-"):  # Microsoft 고지 원문의 공개 연락처
        return re.sub(r"\bdotnet@microsoft\.com\b", "", text)
    if rel == "mac/Sources/hejo/SelfTest.swift":
        text = re.sub(r'"http://10\.0\.0\.5:8080/v1"', '""', text)
        return re.sub(r'"/[U]sers/u(?:/(?:Downloads|Applications)/hejo\.app)?"', '""', text)
    return text


def findings(rel: str, data: bytes, words: tuple[str, ...]) -> set[str]:
    views = [rel, data.decode("utf-8", errors="replace")]
    if b"\x00" in data:
        # 실행 파일과 글꼴 안의 유니코드 문자열도 검사한다.
        for offset in (0, 1):
            views.append(data[offset:].decode("utf-16-le", errors="replace"))
    hits = set()
    for view in views:
        normalized = normalize(view)
        if any(word in normalized for word in words):
            hits.add("외부 검사 목록")
        safe = examples_removed(rel, view)
        hits.update(name for name, regex in PATTERNS.items() if regex.search(safe))
    return hits


def export(dest: Path) -> None:
    words = private_words()
    if dest.exists() or dest.is_symlink() or ".git" in dest.resolve().parts:
        raise SystemExit("아직 없는 새 폴더를 지정하세요.")
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    tracked = [os.fsdecode(b) for b in raw.split(b"\0") if b]
    keep = [rel for rel in tracked if not excluded(rel)]
    print(f"대상 {len(tracked)}개 · 제외 {len(tracked)-len(keep)}개 · 남은 파일 {len(keep)}개")
    if not keep:
        raise SystemExit("복사할 파일이 없습니다.")
    # 검사에 실패하면 대상 폴더에 민감한 파일을 남기지 않는다.
    pending = []
    bad = 0
    for rel in keep:
        path = ROOT / rel
        if not path.is_file() or path.resolve() != path:
            raise SystemExit(f"일반 파일이 아니거나 경로가 바뀌었습니다. {rel}")
        data = path.read_bytes()
        hits = findings(rel, data, words)
        pending.append((rel, data, stat.S_IMODE(path.stat().st_mode)))
        if hits:
            bad += 1
            label = "(파일명 가림)" if findings(rel, b"", words) else rel
            print(f"{label} · {', '.join(sorted(hits))}")
    if bad:
        raise SystemExit(f"개인정보 검사 실패 · {bad}개 파일")
    dest.mkdir(parents=True)
    for rel, data, mode in pending:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(data)
        target.chmod(mode)
    print(f"개인정보 검사 0건 · 복사 {len(keep)}개")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    export(parser.parse_args().dest)
