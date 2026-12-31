"""설치할 파일에서 두 플랫폼의 THIRD_PARTY_LICENSES.txt를 만든다."""
from __future__ import annotations

import csv
import os
import re
from email.parser import BytesHeaderParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_URL = "https://github.com/jkf87/hejo/tree/v0.3.0-beta11"  # 판을 올릴 때 태그도 같이 바꾼다.
LICENSE = re.compile(r"^(?:licen[cs]es?|copying)(?:[._ -]|$)", re.I)
NOTICE = re.compile(r"^(?:notice[s]?|authors|copyright|third[-_ ]?party[-_ ]?(?:notices?|licen[cs]es?))(?:[._ -]|$)", re.I)
EXTRA = Path(__file__).resolve().parent / "licenses_extra"  # 꾸러미에 원문이 빠진 판만. 출처는 그 폴더의 README.md
MURMUR_PENDING = "murmur core — 라이선스 파일이 없습니다. 저장소 주인의 라이선스 결정이 필요합니다."


class Licenses:
    def __init__(self, version: str, platform: str):
        self.sections = [f"Hejo (해조) {version} ({platform})\nCopyright (C) jkf87\n"
                         f"AGPL-3.0-or-later\n소스 받는 곳  {SOURCE_URL or '[미정 · 공개 전 SOURCE_URL 입력]'}\n"
                         "제3자 코드와 모델에는 각각의 라이선스가 적용됩니다.\n"
                         "Codex와 KORMo 모델 가중치는 포함하지 않습니다.\n"]
        self.missing = []
        self.add_file("해조 · AGPL-3.0-or-later", ROOT / "LICENSE")

    def add(self, title: str, body: str) -> None:
        self.sections.append(f"\n{'-' * 72}\n{title}\n{'-' * 72}\n{body}\n")

    def add_bytes(self, title: str, data: bytes) -> bool:
        try:
            body = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.missing.append(f"{title} (UTF-8로 읽을 수 없음)")
            return False
        if not body.strip():
            self.missing.append(f"{title} (빈 파일)")
            return False
        if re.fullmatch(r"(?:https?://\S+|[a-z0-9_.+-]+(?: license)?)", body.strip(), re.I):
            self.missing.append(f"{title} (원문 없이 이름 또는 주소만 있음)")
            return False
        self.add(title, body)
        return True

    def add_file(self, title: str, path: Path) -> bool:
        if not path.is_file() or path.is_symlink():
            self.missing.append(f"{title} ({path.name})")
            return False
        return self.add_bytes(title, path.read_bytes())

    def extra(self, name: str, label: str) -> bool:
        """꾸러미에 없는 원문을 판까지 맞는 폴더에서 넣는다. 판이 다르면 넣지 않는다."""
        files = sorted(p for p in (EXTRA / name).glob("*") if p.is_file())
        return bool(files) and all([self.add_file(f"{label} · {p.name} (공식 저장소 원문)", p) for p in files])

    def runtime(self, bundle: Path, python_license: Path, murdic: Path) -> None:
        self.add_file("CPython 3.14.10 · python-build-standalone 20261110", python_license)
        self.add_file("murdic dictate · MIT", murdic)
        kormo = bundle / "brain/hejo/assets/kormo"
        self.add_file("KORMo-Web-9B · 지시문과 도구 목록", kormo / "NOTICE.md")
        self.add_file("KORMo-Web-9B · Apache-2.0", kormo / "LICENSE")

    def packages(self, site: Path) -> None:
        # 빌드 도구를 실행하는 Python의 패키지 검색 경로를 쓰지 않는다.
        infos = sorted(site.glob("*.dist-info"))
        if not infos:
            self.missing.append("site-packages (*.dist-info 없음)")
        for info in infos:
            metadata = info / "METADATA"
            if not metadata.is_file() or info.is_symlink():
                self.missing.append(f"{info.name} (METADATA)")
                continue
            m = BytesHeaderParser().parsebytes(metadata.read_bytes())
            name, version = m.get("Name"), m.get("Version")
            if not name or not version:
                self.missing.append(f"{info.name} (Name 또는 Version)")
                continue
            label = f"{name} {version}"
            key = name.lower().replace("_", "-")
            description = m.get("License-Expression") or (m.get("License") or "").split("\n")[0][:120]
            if key in ("certifi", "tqdm"):
                description += f"\nMPL 소스 · {label}\nhttps://pypi.org/project/{key}/{version}/#files"
            self.add(label, description)
            files = {p.relative_to(info).as_posix(): p for p in info.rglob("*") if p.is_file()}
            declared_files = m.get_all("License-File", [])
            for declared in declared_files:
                if declared not in files and f"licenses/{declared}" not in files:
                    self.missing.append(f"{label} ({declared})")
            # 일부 휠은 dist-info가 아닌 패키지 폴더에 LICENSE와
            # ThirdPartyNotices.txt를 넣는다. RECORD가 가리키는 묶음 안 파일만 읽는다.
            record = info / "RECORD"
            if record.is_file():
                with record.open(encoding="utf-8", newline="") as fh:
                    for row in csv.reader(fh):
                        if not row:
                            continue
                        part = Path(row[0])
                        if not (LICENSE.match(part.name) or NOTICE.match(part.name)):
                            continue
                        if part.is_absolute() or ".." in part.parts or part.drive:
                            self.missing.append(f"{label} (묶음 밖 라이선스 경로)")
                            continue
                        if part.parts[0] == info.name:
                            if not (site / part).is_file():
                                self.missing.append(f"{label} ({part.name})")
                            continue
                        file = site / part
                        if not file.resolve().is_relative_to(site.resolve()):
                            self.missing.append(f"{label} (묶음 밖 라이선스 경로)")
                            continue
                        files[part.as_posix()] = file
            found = False
            for rel, file in sorted(files.items()):
                is_license = bool(LICENSE.match(file.name))
                if not (is_license or NOTICE.match(file.name) or rel.startswith("licenses/") or rel in declared_files):
                    continue
                ok = self.add_file(f"{label} · {rel}", file)
                # 다른 라이브러리의 하위 폴더 고지로 본체 원문을 대신하지 않는다.
                if is_license and ok and (info in file.parents or file.parent == site / key.replace("-", "_")):
                    found = True
            if not found and not self.extra(f"{key}-{version}", label):
                self.missing.append(f"{label} · {MURMUR_PENDING}" if key == "murmur" else f"{label} (LICENSE 또는 COPYING)")

    def write(self, bundle: Path) -> None:
        if self.missing:
            listed = "\n- ".join(self.missing)
            # 만든 사람이 자기 컴퓨터에서 써 보는 빌드만 통과시킨다. 고지 맨 앞에 배포 금지와 빠진 목록을 남긴다.
            if os.environ.get("OSD_TEST_BUILD") != "1":
                raise SystemExit("라이선스 원문 또는 고지 누락 · 빌드 중단\n- " + listed)
            self.sections.insert(0, "시험용 빌드 · 배포 금지\n아래 원문이 아직 없습니다.\n- " + listed + "\n\n")
            print("시험용 빌드 · 배포 금지. 빠진 원문:\n- " + listed, flush=True)
        # Windows에서도 원문 줄바꿈을 다시 바꾸지 않는다.
        (bundle / "THIRD_PARTY_LICENSES.txt").write_bytes("".join(self.sections).encode("utf-8"))
