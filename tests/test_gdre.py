import os
import plistlib
import stat
from pathlib import Path

import pytest

from tesla_model_extractor import gdre
from tesla_model_extractor.gdre import BINARY_NAMES, Gdre, GdreError, resolve_binary


def make_app(parent: Path, name: str = "Godot RE Tools", executable: bool = True) -> Path:
    """The layout of the macOS release zip: `Godot RE Tools.app/Contents/MacOS/Godot RE Tools`."""
    app = parent / f"{name}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": name}))
    binary = app / "Contents" / "MacOS" / name
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755 if executable else 0o644)
    return app


def test_macos_binary_name_matches_the_release_zip(tmp_path: Path):
    app = make_app(tmp_path)
    assert (tmp_path / BINARY_NAMES["macos"]).is_file()
    assert BINARY_NAMES["macos"].startswith(app.name)


def test_resolve_app_bundle(tmp_path: Path):
    app = make_app(tmp_path)
    assert resolve_binary(app, "macos") == app / "Contents" / "MacOS" / "Godot RE Tools"


def test_resolve_renamed_app_bundle_without_plist(tmp_path: Path):
    app = make_app(tmp_path, name="GDRE")
    (app / "Contents" / "Info.plist").unlink()
    (tmp_path / "GDRE.app").rename(tmp_path / "My GDRE.app")
    assert resolve_binary(tmp_path / "My GDRE.app", "macos") == tmp_path / "My GDRE.app/Contents/MacOS/GDRE"


def test_resolve_folder_with_unpacked_release(tmp_path: Path):
    make_app(tmp_path)
    assert resolve_binary(tmp_path, "macos") == tmp_path / BINARY_NAMES["macos"]


def test_resolve_folder_with_renamed_app(tmp_path: Path):
    make_app(tmp_path, name="Something Else")
    assert resolve_binary(tmp_path, "macos") == tmp_path / "Something Else.app/Contents/MacOS/Something Else"


def test_resolve_plain_binary_and_missing(tmp_path: Path):
    exe = tmp_path / "gdre_tools.x86_64"
    exe.write_text("")
    assert resolve_binary(exe, "linux") == exe
    assert resolve_binary(tmp_path / "missing", "linux") is None
    assert resolve_binary(tmp_path / "empty-dir", "macos") is None


@pytest.mark.skipif(os.name == "nt", reason="executable bit")
def test_locate_explicit_app_bundle(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("GDRE_TOOLS", raising=False)
    monkeypatch.setattr(gdre, "host_os", lambda: "macos")
    app = make_app(tmp_path, executable=False)
    found = Gdre.locate(str(app), allow_download=False)
    assert found.binary == app / "Contents" / "MacOS" / "Godot RE Tools"
    assert found.binary.stat().st_mode & stat.S_IXUSR


def test_locate_reuses_cached_macos_download(tmp_path: Path, monkeypatch):
    """An earlier release looked for the wrong path inside the zip, leaving the app unpacked but unused."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("GDRE_TOOLS", raising=False)
    monkeypatch.setattr(gdre, "host_os", lambda: "macos")
    monkeypatch.setattr(gdre.shutil, "which", lambda name: None)
    cached = gdre.cache_dir() / f"v{gdre.GDRE_VERSION}"
    cached.mkdir(parents=True)
    make_app(cached)
    assert Gdre.locate(None, allow_download=False).binary == cached / BINARY_NAMES["macos"]


def test_locate_names_the_wrong_explicit_path(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("GDRE_TOOLS", raising=False)
    monkeypatch.setattr(gdre.shutil, "which", lambda name: None)
    with pytest.raises(GdreError, match="not found at .*nowhere"):
        Gdre.locate(str(tmp_path / "nowhere"), allow_download=False)
