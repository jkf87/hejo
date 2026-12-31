#!/usr/bin/env python3
"""해조 배포판: build/release/hejo-<판>-arm64.dmg

앱 하나에 브레인(Python), 파이썬 런타임(python-build-standalone), 받아쓰기 엔진(머딕 dictate)을 넣는다.
머딕 배포판(~/murmur-dictate/scripts/build-release.py)과 같은 방식: 런타임 sha256 확인, 고정 꾸러미 --no-deps,
번들 밖 경로 고치기, 로컬 인증서 서명. 모델 파일은 넣지 않는다(셋업에서 동의를 받고 받는다).
Codex 는 넣지 않는다(docs/PACKAGING.md 「Codex」).

    python3 mac/scripts/build-release.py            # 배포판 (번들 ID local.hejo.mac, 0.1.1 과 같은 서명자)
    python3 mac/scripts/build-release.py --no-dmg --test-copy   # 시험 앱만(local.hejo.setuptest)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from bundle_licenses import Licenses

MAC = ROOT / "mac"
RELEASE = ROOT / "build/release"
CACHE = ROOT / "build/cache"
WORK = RELEASE / "work"
APP = WORK / "hejo.app"
RES = APP / "Contents/Resources"
RUNTIME = RES / "python"
BUNDLE_ID = "local.hejo.mac"
TEST_BUNDLE_ID = "local.hejo.setuptest"

# python-build-standalone 3.14.10 (release 20261110), 머딕 배포판과 같은 것. 체크섬은 그 릴리스의 SHA256SUMS.
PBS_NAME = "cpython-3.14.10+20261110-aarch64-apple-darwin-install_only.tar.gz"
PBS_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261110/"
           "cpython-3.14.10%2B20261110-aarch64-apple-darwin-install_only.tar.gz")
PBS_SHA256 = "42031ed5f0d38777335252c8c77d64708c8010dd67c128246bdec25000672666"
# 받아쓰기 엔진: 머딕 저장소의 dictate 꾸러미(이 커밋), 머딕 배포판과 같은 고정 꾸러미.
MURDIC_REPO = Path(os.environ.get("OSD_MURDIC_REPO", Path.home() / "murmur-dictate"))
MURDIC_COMMIT = "dafba21"
MLX_WHISPER = "mlx-whisper==0.4.3"
MURMUR = ("murmur @ git+https://github.com/jkf87/murmur.git@0c0c409de45504686ad080bf3c576816444b4fa4"
          "#subdirectory=core")
MIN_MACOS = "14.0"
MIN_MACOS_PACKAGES = ("mlx", "mlx-metal")
MIN_MACOS_PLATFORM = f"macosx_{MIN_MACOS.replace('.', '_')}_arm64"
TOOL_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
RUNTIME_BIN_KEEP = {"python3", "python3.14"}
MACHO_MAGIC = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"}
SYSTEM_PREFIXES = ("/usr/lib", "/System/")


def run(*command, env: dict | None = None, cwd=None) -> None:
    print("+", " ".join(str(p) for p in command), flush=True)
    subprocess.run([str(p) for p in command], check=True, env=env, cwd=cwd)


def out(*command) -> str:
    return subprocess.run([str(p) for p in command], capture_output=True, text=True, check=True).stdout


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def version() -> str:
    return plistlib.loads((MAC / "Resources/Info.plist").read_bytes())["CFBundleShortVersionString"]


def fetch_runtime() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    archive = CACHE / PBS_NAME
    if not archive.exists():
        shared = MURDIC_REPO / "build/cache" / PBS_NAME   # 머딕이 이미 받은 같은 파일(읽기만)
        if shared.exists() and sha256(shared) == PBS_SHA256:
            shutil.copyfile(shared, archive)
    if not archive.exists() or sha256(archive) != PBS_SHA256:
        part = archive.with_name(archive.name + ".part")
        print("downloading", PBS_NAME, flush=True)
        with urllib.request.urlopen(PBS_URL, timeout=300) as r, part.open("wb") as t:
            shutil.copyfileobj(r, t)
        part.replace(archive)
    if sha256(archive) != PBS_SHA256:
        archive.unlink()
        raise SystemExit(f"checksum mismatch for {PBS_NAME}; removed")
    return archive


def swift_binary() -> Path:
    # 소스 경로(빌드한 사람의 홈)가 실행 파일에 남지 않게 바꾼다.
    flags = ["-Xswiftc", "-file-prefix-map", "-Xswiftc", f"{ROOT}=hejo",
             "-Xswiftc", "-debug-prefix-map", "-Xswiftc", f"{ROOT}=hejo"]
    run("swift", "build", "-c", "release", *flags, cwd=MAC)
    bin_dir = subprocess.run(["swift", "build", "-c", "release", *flags, "--show-bin-path"], cwd=MAC, capture_output=True,
                             text=True, check=True).stdout.strip()
    return Path(bin_dir) / "hejo"


def refresh_app(binary: Path) -> None:
    """새 빌드와 재사용 빌드가 같은 실행 파일·설정·소스를 넣도록 한다."""
    c = APP / "Contents"
    RES.mkdir(parents=True, exist_ok=True)
    # 세 폴더는 전부 여기서 만든다. 옛 이름, 지운 모듈, 캐시를 함께 정리한다.
    for folder in (c / "MacOS", RES / "brain", RES / "voice"):
        remove(folder)
    (c / "MacOS").mkdir()
    info = plistlib.loads((MAC / "Resources/Info.plist").read_bytes())
    info["LSMinimumSystemVersion"] = MIN_MACOS
    (c / "Info.plist").write_bytes(plistlib.dumps(info))
    shutil.copyfile(binary, c / "MacOS/hejo")
    os.chmod(c / "MacOS/hejo", 0o755)
    run("/usr/bin/strip", "-S", "-x", c / "MacOS/hejo")   # 기호·디버그 경로를 뺀다
    # --reuse로 만든 앱에도 새 실행 파일의 아이콘을 넣는다.
    run("swift", MAC / "scripts/app-icon.swift", binary, RES / "AppIcon.icns")
    shutil.copyfile(MAC / "Resources/models.json", RES / "models.json")
    shutil.copytree(ROOT / "brain/src/hejo", RES / "brain/hejo",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (RES / "voice").mkdir()
    shutil.copyfile(ROOT / "voice/hejo_voice.py", RES / "voice/hejo_voice.py")


def reuse_bundle(binary: Path) -> bool:
    # 설치된 앱은 보지 않고 work/ 안의 빌드 결과만 이어 쓴다.
    old = WORK / "openskydive.app"
    if not APP.exists() and old.is_dir() and not old.is_symlink():
        old.rename(APP)
    if not APP.is_dir():
        return False
    if APP.is_symlink() or RES.resolve() != RES:
        raise SystemExit("work/ 안의 일반 앱 폴더만 재사용할 수 있습니다.")
    refresh_app(binary)
    for p in list(APP.rglob("__pycache__")):
        remove(p)
    return True


def build_bundle(archive: Path, binary: Path) -> None:
    if WORK.exists():
        shutil.rmtree(WORK)
    refresh_app(binary)
    # 머딕 dictate(고정 커밋)
    tar = RELEASE / "dictate.tar"
    run("git", "-C", MURDIC_REPO, "archive", "-o", tar, MURDIC_COMMIT, "dictate", "LICENSE")
    run("/usr/bin/tar", "-xf", tar, "-C", RES)
    tar.unlink()
    (RES / "LICENSE").rename(RES / "LICENSE.murdic")
    run("/usr/bin/tar", "-xzf", archive, "-C", RES)


def pins(path: Path) -> dict[str, str]:
    d = {}
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line and "@" not in line:
            n, v = line.split("==", 1)
            d[n.strip().lower().replace("_", "-")] = line
    return d


def install_packages() -> None:
    py = RUNTIME / "bin/python3"
    env = {"PATH": TOOL_PATH, "HOME": os.environ["HOME"], "LANG": "en_US.UTF-8",
           "PIP_CONFIG_FILE": os.devnull, "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    pip = [py, "-s", "-m", "pip", "install", "--no-deps", "--no-compile", "--disable-pip-version-check", "--no-warn-script-location"]
    voice = MAC / "scripts/voice-requirements.txt"
    run(*pip, "-r", voice, env=env)
    run(*[p for p in pip if p != "--no-deps"], "-r", MAC / "scripts/voice-engine-requirements.txt", "-c", voice, env=env)
    run(*pip, MLX_WHISPER, env=env)
    run(*pip, MURMUR, env=env)
    # 브레인: 머딕 고정판에 없는 이름만 더한다.
    have = pins(voice)
    brain = [line for n, line in pins(MAC / "scripts/brain-requirements.txt").items() if n not in have]
    run(*pip, *brain, env=env)
    install_min_macos_wheels(py, pip, env)
    # 의존 확인. mlx-whisper 가 선언만 하고 머딕이 쓰지 않는 torch·more-itertools 는 일부러 뺐다(머딕 배포판과 같음).
    chk = subprocess.run([str(py), "-s", "-m", "pip", "check"], env=env, capture_output=True, text=True)
    left = [l for l in chk.stdout.splitlines() if l.strip() and not re.match(r"mlx-whisper .* requires (torch|more-itertools),", l)]
    if left:
        raise SystemExit("pip check:\n" + "\n".join(left))


def pinned(package: str) -> str:
    return pins(MAC / "scripts/voice-requirements.txt")[package]


def install_min_macos_wheels(py: Path, pip: list, env: dict) -> None:
    wheels = CACHE / f"wheels-{MIN_MACOS_PLATFORM}"
    shutil.rmtree(wheels, ignore_errors=True)
    wheels.mkdir(parents=True)
    run(py, "-s", "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "--disable-pip-version-check",
        "--platform", MIN_MACOS_PLATFORM, "--python-version", "3.14", "--implementation", "cp", "--abi", "cp314",
        "--dest", wheels, *(pinned(n) for n in MIN_MACOS_PACKAGES), env=env)
    files = sorted(wheels.glob("*.whl"))
    if len(files) != len(MIN_MACOS_PACKAGES) or any(MIN_MACOS_PLATFORM not in p.name for p in files):
        raise SystemExit(f"expected {MIN_MACOS_PLATFORM} wheels, got {[p.name for p in files]}")
    run(*pip, "--force-reinstall", *files, env=env)
    site = RUNTIME / "lib/python3.14/site-packages"
    for direct in site.glob("*.dist-info/direct_url.json"):
        # 파일에서 설치하면 빌드한 사람의 캐시 경로가 남는다. git 으로 설치한 것(murmur·mlx-audio)은 커밋 주소만 남아 둔다.
        # 설치 출처 기록(direct_url.json)은 빌드한 사람의 캐시 경로나 저장소 주인 이름을 담을 수 있어 모두 뺀다.
        if True:
            record = direct.parent / "RECORD"
            entry = f"{direct.parent.name}/direct_url.json,"
            record.write_text("".join(l for l in record.read_text().splitlines(keepends=True) if not l.startswith(entry)))
            direct.unlink()


def remove(p: Path) -> None:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    elif p.exists() or p.is_symlink():
        p.unlink()


def prune() -> None:
    lib = RUNTIME / "lib"
    stdlib = lib / "python3.14"
    site = stdlib / "site-packages"
    doomed = [RUNTIME / "include", RUNTIME / "share", lib / "pkgconfig", lib / "libpython3.14.dylib",
              *lib.glob("lib*tcl*"), *lib.glob("tcl*"), *lib.glob("tk*"), *lib.glob("itcl*"), *lib.glob("thread*"),
              *stdlib.glob("config-*"), stdlib / "test", stdlib / "idlelib", stdlib / "tkinter",
              stdlib / "turtledemo", stdlib / "ensurepip", site / "pip", site / "README.txt",
              *site.glob("pip-*.dist-info"), *(stdlib / "lib-dynload").glob("_tkinter*.so")]
    doomed += [p for p in (RUNTIME / "bin").iterdir() if p.name not in RUNTIME_BIN_KEEP]
    doomed += [p for p in site.rglob("*") if p.is_dir() and p.name in {"tests", "test"}]
    for p in doomed:
        remove(p)
    for p in list(APP.rglob("__pycache__")):
        remove(p)
    for p in list(APP.rglob("*.pyc")):
        remove(p)


def macho_files(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            with p.open("rb") as h:
                if h.read(4) in MACHO_MAGIC:
                    yield p


def scrub_load_paths() -> None:
    """모든 로드 경로를 번들 안이나 시스템 라이브러리로. 고친 파일은 임시 서명(앱 서명은 뒤에)."""
    for p in macho_files(APP):
        edits = []
        ident = [l.strip() for l in out("/usr/bin/otool", "-D", p).splitlines()[1:] if l.strip() and not l.rstrip().endswith(":")]
        if ident and ident[0].startswith("/") and not ident[0].startswith(SYSTEM_PREFIXES):
            edits += ["-id", f"@loader_path/{p.name}"]
        load = out("/usr/bin/otool", "-l", p).splitlines()
        for i, line in enumerate(load):
            if "cmd LC_RPATH" in line:
                rp = load[i + 2].split("path ", 1)[1].split(" (offset")[0]
                if rp.startswith("/") and not rp.startswith(SYSTEM_PREFIXES):
                    edits += ["-delete_rpath", rp]
        if edits:
            run("/usr/bin/install_name_tool", *edits, p)
            run("/usr/bin/codesign", "--force", "--sign", "-", p)


def licenses() -> None:
    book = Licenses(version(), "macOS")
    lib = RUNTIME / "lib/python3.14"
    book.runtime(RES, lib / "LICENSE.txt", RES / "LICENSE.murdic")
    model = next(m for m in json.loads((RES / "models.json").read_text())["voice_models"]
                 if m["id"] == "cohere2_ko")
    book.add("받아쓰기 모델 · 설치 후 동의를 받아 따로 받음", (
        "원본 Cohere Labs · https://huggingface.co/CohereLabs/cohere-transcribe-2.0 (48365bd)\n"
        "한국어 용어 인식을 조정하고 MLX 8비트로 변환한 파생 모델입니다.\n"
        f"{model['source']}/tree/{model['revision']} · {model['license']}\n"
        "가중치와 LICENSE는 모델 폴더에 함께 받습니다."))
    book.packages(lib / "site-packages")
    book.write(RES)


def sign(app: Path, bundle_id: str) -> None:
    run("/usr/bin/xattr", "-cr", app)
    run(MAC / "scripts/sign-local.sh", app, env={**os.environ, "BUNDLE_ID": bundle_id})
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)


def test_copy() -> Path:
    """시험 앱: 다른 번들 ID 와 이름, 다른 설정 폴더(hejo-setuptest). 사용자의 권한 목록과 섞이지 않는다."""
    dst = RELEASE / "test/hejo-setuptest.app"
    shutil.rmtree(dst.parent, ignore_errors=True)
    dst.parent.mkdir(parents=True)
    run("/usr/bin/ditto", APP, dst)
    info = plistlib.loads((dst / "Contents/Info.plist").read_bytes())
    info["CFBundleIdentifier"] = TEST_BUNDLE_ID
    info["CFBundleName"] = "hejo-setuptest"
    (dst / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    sign(dst, TEST_BUNDLE_ID)
    return dst


DMGBUILD = "dmgbuild==1.6.5"   # MIT. Finder 를 부르지 않고 .DS_Store(창 배치·바탕)를 직접 쓴다.


def make_dmg(ver: str, binary: Path) -> Path:
    stage = RELEASE / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copyfile(RES / "THIRD_PARTY_LICENSES.txt", stage / "THIRD_PARTY_LICENSES.txt")
    bg = stage / "background.png"
    with tempfile.TemporaryDirectory() as tmp:
        run(binary, "--dmg-background", bg, env=dict(os.environ, HEJO_SUPPORT_DIR=tmp))
    final = RELEASE / f"hejo-{ver}-arm64.dmg"
    final.unlink(missing_ok=True)
    settings = stage / "settings.py"
    settings.write_text(f"""
format = "UDZO"
compression_level = 9
filesystem = "HFS+"
files = [{str(APP)!r}, {str(stage / "THIRD_PARTY_LICENSES.txt")!r}]
symlinks = {{"Applications": "/Applications"}}
icon_locations = {{"hejo.app": (160, 200), "Applications": (480, 200), "THIRD_PARTY_LICENSES.txt": (575, 318)}}
background = {str(bg)!r}
window_rect = ((120, 120), (640, 400))
default_view = "icon-view"
show_toolbar = False
show_status_bar = False
show_sidebar = False
icon_size = 96
text_size = 13
""")
    run("uvx", "--from", DMGBUILD, "dmgbuild", "-s", settings, "hejo", final)
    shutil.rmtree(stage)
    return final


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-dmg", action="store_true")
    ap.add_argument("--test-copy", action="store_true", help="시험 앱(local.hejo.setuptest)도 만든다")
    ap.add_argument("--reuse", action="store_true", help="work/의 런타임·꾸러미를 두고 앱 실행 파일·설정·브레인·음성 연결을 갱신한다")
    a = ap.parse_args()
    ver = version()
    binary = swift_binary()
    if not (a.reuse and reuse_bundle(binary)):
        build_bundle(fetch_runtime(), binary)
        install_packages()
        prune()
    scrub_load_paths()
    licenses()
    sign(APP, BUNDLE_ID)
    size = sum(p.stat().st_size for p in APP.rglob("*") if p.is_file())
    print(f"app {APP} {size / 1e6:.1f} MB (unpacked)")
    if a.test_copy:
        print("test app", test_copy())
    if not a.no_dmg:
        dmg = make_dmg(ver, binary)
        print(f"DMG {dmg} {dmg.stat().st_size / 1e6:.1f} MB sha256={sha256(dmg)}")


if __name__ == "__main__":
    main()
