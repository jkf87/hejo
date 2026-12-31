"""python.exe -s -I licenses.py <묶음> <확인한 NuGet 폴더> <ISCC.exe>"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))
from bundle_licenses import Licenses
from nano_public import NOTICE


def dotnet(book: Licenses, packages: Path) -> None:
    # release.ps1이 크기와 SHA-512를 확인하고 publish에 쓴 바로 그 두 팩을 읽는다.
    manifest = json.loads((HERE / "downloads.json").read_text(encoding="utf-8"))
    for row in manifest["nuget"]:
        package = packages / row["name"]
        if not package.is_file():
            book.missing.append(package.name)
            continue
        with zipfile.ZipFile(package) as archive:
            for required in ("LICENSE", "THIRD-PARTY-NOTICES"):
                matches = [p for p in archive.namelist()
                           if re.sub("[-_ ]", "", Path(p).stem.upper()) == required.replace("-", "")
                           and Path(p).suffix.lower() in ("", ".txt", ".md") and not p.endswith("/")]
                desktop = re.fullmatch(r"microsoft\.windowsdesktop\.app\.runtime\.win-x64\.(\d+\.\d+\.\d+)\.nupkg", package.name, re.I)
                if not matches and required == "THIRD-PARTY-NOTICES" and desktop and book.extra(f"windowsdesktop-{desktop[1]}", ".NET Windows Desktop"):
                    continue
                if not matches:
                    book.missing.append(f"{package.name} ({required})")
                for member in matches:
                    book.add_bytes(f".NET · {package.name} · {member}", archive.read(member))


def licenses(stage: Path, packages: Path, iscc: Path) -> None:
    iss = (HERE / "hejo.iss").read_text(encoding="utf-8-sig")
    version = re.search(r'^#define AppVer "([^"]+)"', iss, re.M)[1]
    book = Licenses(version, "Windows")
    book.runtime(stage, stage / "python/LICENSE.txt", stage / "voice/win/LICENSE.murdic")
    dotnet(book, packages)
    book.add_file("Pretendard 1.3.9 · SIL OFL 1.1", stage / "licenses/OFL-Pretendard.txt")
    book.add_file("Inno Setup · 설치 및 제거 프로그램", iscc.parent / "license.txt")
    book.add("Cohere Transcribe 2.0 Nano · 한국어 ONNX · CPU", NOTICE)
    book.add_file("Cohere Transcribe 2.0 Nano · Apache-2.0", stage / "voice/nano/LICENSE")
    book.packages(stage / "python/Lib/site-packages")
    book.write(stage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("iscc", type=Path)
    args = parser.parse_args()
    licenses(args.stage, args.packages, args.iscc)
