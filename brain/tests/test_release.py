"""실제 설치, 모델 실행, 통신 없이 공개 준비 도구를 검사한다."""
import importlib.util
import json
import os
import plistlib
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(rel):
    spec = importlib.util.spec_from_file_location(Path(rel).stem, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_brain_environment_and_commands():
    scripts = tomllib.loads((ROOT / "brain/pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts["hejo"] == scripts["openskydive"] == "hejo.cli:main"
    # 패키지를 처음 불러오는 별도 프로세스에서 protocol이 읽은 값까지 확인한다.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HEJO_", "OPENSKYDIVE_"))}
    env.update(OPENSKYDIVE_SOCK="old.sock", OPENSKYDIVE_RUNS="old", HEJO_RUNS="new",
               OPENSKYDIVE_CONN="old.json", HEJO_CONN="", PYTHONPATH=str(ROOT / "brain/src"))
    subprocess.run([sys.executable, "-c", """
import os
from pathlib import Path
from hejo.protocol import conn_path, runs_dir, sock_path
assert sock_path() == Path("old.sock") and runs_dir() == Path("new")
assert os.environ["HEJO_CONN"] == "" and conn_path().parts[-2:] == ("hejo", "brain.json")
del os.environ["HEJO_SOCK"], os.environ["HEJO_RUNS"]
assert sock_path().parts[-2:] == ("hejo", "agent.sock")
assert runs_dir().parts[-2:] == ("hejo", "runs")
"""], env=env, check=True)


def test_windows_brain_paths(tmp_path, monkeypatch):
    from hejo import protocol
    env = {"LOCALAPPDATA": str(tmp_path)}
    monkeypatch.setattr(protocol, "os", SimpleNamespace(name="nt", environ=env))
    assert protocol.conn_path() == tmp_path / "hejo/brain.json"
    assert protocol.runs_dir() == tmp_path / "hejo/runs"
    env.update(HEJO_CONN="custom.json", HEJO_RUNS="custom")
    assert protocol.conn_path() == Path("custom.json")
    assert protocol.runs_dir() == Path("custom")


def test_reuse_replaces_old_bundle_content(tmp_path, monkeypatch):
    build = load("mac/scripts/build-release.py")
    build.WORK = tmp_path.resolve()
    build.APP = build.WORK / "hejo.app"
    build.RES = build.APP / "Contents/Resources"
    old = build.WORK / "openskydive.app/Contents"
    for rel in ("MacOS/openskydive", "Resources/brain/openskydive/cli.py", "Resources/voice/openskydive_voice.py",
                "Resources/python/marker", "Info.plist"):
        path = old / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old")
    binary = tmp_path / "binary"
    binary.write_bytes(b"new")
    monkeypatch.setattr(build, "run", lambda *args: None)  # 가짜 실행 파일에 strip을 돌리지 않는다.
    for _ in range(2):
        assert build.reuse_bundle(binary)
        assert not list(build.WORK.rglob("openskydive*"))
        assert (build.APP / "Contents/MacOS/hejo").read_bytes() == b"new"
        assert (build.RES / "brain/hejo/cli.py").is_file()
        assert (build.RES / "voice/hejo_voice.py").is_file()
        assert (build.RES / "python/marker").read_bytes() == b"old"
        info = plistlib.loads((build.APP / "Contents/Info.plist").read_bytes())
        current = plistlib.loads((ROOT / "mac/Resources/Info.plist").read_bytes())
        assert info == dict(current, CFBundleIconFile="AppIcon", LSMinimumSystemVersion=build.MIN_MACOS)
        assert info["CFBundleIdentifier"] == build.BUNDLE_ID == "local.hejo.mac"
        assert info["CFBundleExecutable"] == info["CFBundleName"] == "hejo"
        assert info["CFBundleDisplayName"] == "해조" and "해조" in info["NSMicrophoneUsageDescription"]


@pytest.fixture
def notices(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    from bundle_licenses import Licenses
    return Licenses("test", "test")


def distribution(site, name):
    info = site / f"{name}-1.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Name: {name}\nVersion: 1\n")
    return info


def test_notice_does_not_replace_license(tmp_path, notices):
    info = distribution(tmp_path, "example")
    (info / "NOTICE.txt").write_text("Notice only.")
    distribution(tmp_path, "murmur")
    notices.packages(tmp_path)
    with pytest.raises(SystemExit) as exc:
        notices.write(tmp_path)
    assert "example 1" in str(exc.value) and "murmur core" in str(exc.value)
    assert not (tmp_path / "THIRD_PARTY_LICENSES.txt").exists()


def test_texts_from_dist_info_and_record(tmp_path, notices):
    site = tmp_path / "site-packages"
    for name in ("tqdm", "certifi"):
        folder = distribution(site, name) / "licenses"
        folder.mkdir()
        (folder / "LICENCE").write_bytes(b"Example text.\r\nLine two.\r\n")
        (folder / "NOTICE").write_text("Example notice.")
    info = distribution(site, "example")
    pkg = site / "example"
    pkg.mkdir()
    (pkg / "LICENSE").write_text("Package text.")
    (pkg / "ThirdPartyNotices.txt").write_text("Third party credits.")
    (info / "RECORD").write_text("example/LICENSE,,\nexample/ThirdPartyNotices.txt,,\n")
    notices.packages(site)
    notices.write(tmp_path)
    data = (tmp_path / "THIRD_PARTY_LICENSES.txt").read_bytes()
    assert (ROOT / "LICENSE").read_bytes() in data
    assert data.count(b"Example text.\r\nLine two.\r\n") == data.count(b"Example notice.") == 2
    assert b"Package text." in data and b"Third party credits." in data
    for name in ("tqdm", "certifi"):
        assert f"https://pypi.org/project/{name}/1/#files".encode() in data


def test_dotnet_notices_needed_for_each_pack(tmp_path, notices, monkeypatch):
    win = load("win/installer/licenses.py")
    monkeypatch.setattr(win, "HERE", tmp_path)
    packs = [{"name": "core.nupkg"}, {"name": "desktop.nupkg"}]
    (tmp_path / "downloads.json").write_text(json.dumps({"nuget": packs}))
    for pack in packs:
        with zipfile.ZipFile(tmp_path / pack["name"], "w") as archive:
            archive.writestr("LICENSE.TXT", "Package text.")
            if pack == packs[0]:
                archive.writestr("THIRD-PARTY-NOTICES.TXT", "Third party credits.")
    win.dotnet(notices, tmp_path)
    assert notices.missing == ["desktop.nupkg (THIRD-PARTY-NOTICES)"]


def test_export_checks_paths_and_content_before_writing(tmp_path, monkeypatch):
    monkeypatch.setenv("HEJO_PRIVATE_WORDS", str(tmp_path / "words"))
    ex = load("tools/export_public.py")
    monkeypatch.setattr(ex, "ROOT", tmp_path)
    assert ex.WORDS == tmp_path / "words"
    monkeypatch.setattr(ex.subprocess, "check_output", lambda *a, **kw: b"main.py\0docs/evidence_example.md\0")
    out = tmp_path / "out"
    src = tmp_path / "main.py"
    src.write_text("Example")
    with pytest.raises(SystemExit, match="private_words"):
        ex.export(out)
    ex.WORDS.write_text("EXAMPLE\n")
    with pytest.raises(SystemExit, match="개인정보"):
        ex.export(out)
    assert not out.exists()
    assert ex.findings("example.py", b"", ex.private_words())
    src.write_text("print(42)")
    src.chmod(0o755)
    ex.export(out)
    assert list(out.iterdir()) == [out / "main.py"]
    assert (out / "main.py").stat().st_mode == src.stat().st_mode
    with pytest.raises(SystemExit):
        ex.export(out)


def test_privacy_patterns():
    ex = load("tools/export_public.py")
    for sample in ("/Users/" + "example", "demo@" + "example.org", "010-" + "1234-5678",
                   "192.168." + "1.20", "100.64." + "1.20", "sk-" + "X" * 24):
        for encoding in ("utf-8", "utf-16-le"):
            assert ex.findings("main", sample.encode(encoding), ()), encoding


def test_nano_rejects_expanded_manifest(tmp_path, monkeypatch):
    nano = load("tools/nano_public.py")
    data = json.loads(nano.MANIFEST.read_text())
    data["files"].append({"file": "extra.txt", "size": 0, "sha256": ""})
    manifest = tmp_path / "nano.json"
    manifest.write_text(json.dumps(data))
    monkeypatch.setattr(nano, "MANIFEST", manifest)
    source = tmp_path / "source"
    source.mkdir()
    with pytest.raises(SystemExit, match="허용 목록"):
        nano.prepare(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_only_marked_test_build_passes_with_missing_texts(tmp_path, notices, monkeypatch):
    distribution(tmp_path, "example")
    notices.packages(tmp_path)
    monkeypatch.setenv("OSD_TEST_BUILD", "1")
    notices.write(tmp_path)
    head = (tmp_path / "THIRD_PARTY_LICENSES.txt").read_text()[:200]
    assert head.startswith("시험용 빌드 · 배포 금지") and "example 1" in head


def test_extra_texts_match_exact_version(tmp_path, notices, monkeypatch):
    site = tmp_path / "site-packages"
    for name, version in (("tokenizers", "0.23.3"), ("sentencepiece", "9.9.9")):
        info = site / f"{name}-{version}.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n")
    notices.packages(site)
    assert notices.missing == ["sentencepiece 9.9.9 (LICENSE 또는 COPYING)"]
    assert "Apache License" in "".join(notices.sections)


def test_windows_desktop_notice_comes_from_official_text(tmp_path, notices):
    import zipfile
    win = load("win/installer/licenses.py")
    row = next(r["name"] for r in __import__("json").loads((ROOT / "win/installer/downloads.json").read_text())["nuget"]
               if "windowsdesktop" in r["name"])
    for r in __import__("json").loads((ROOT / "win/installer/downloads.json").read_text())["nuget"]:
        with zipfile.ZipFile(tmp_path / r["name"], "w") as archive:
            archive.writestr("LICENSE.TXT", "Package text.")
            if r["name"] != row:
                archive.writestr("THIRD-PARTY-NOTICES.TXT", "Notices text.")
    win.dotnet(notices, tmp_path)
    assert notices.missing == [] and "THIRD-PARTY-NOTICES.wpf.txt" in "".join(notices.sections)
