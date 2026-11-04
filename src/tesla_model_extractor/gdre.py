"""Locate, download (pinned + checksum-verified) and run GDRE Tools (https://github.com/GDRETools/gdsdecomp, MIT)."""

from __future__ import annotations

import hashlib
import logging
import os
import platform
import plistlib
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import GDRE_VERSION

log = logging.getLogger(__name__)

# Release assets of the pinned version, sha256 from the GitHub release metadata.
RELEASES: dict[str, dict[str, str]] = {
    "2.6.4": {
        "linux": "eda8cb09e64a060728fa371aa80ae148d3c5584a7de2f553699936daa84e7b4e",
        "macos": "a76051666f1a54333fb86de856ed12232077c73711662cd838044f7c3c4c51eb",
        "windows": "62e06406a08da639e81afb14dcb071beb738be275469e8e980516957b5ebec47",
    }
}
URL = "https://github.com/GDRETools/gdsdecomp/releases/download/v{version}/GDRE_tools-v{version}-{os}.zip"
BINARY_NAMES = {
    "linux": "gdre_tools.x86_64",
    "macos": "Godot RE Tools.app/Contents/MacOS/Godot RE Tools",
    "windows": "gdre_tools.exe",
}


class GdreError(RuntimeError):
    pass


class GdreCancelled(GdreError):
    pass


Progress = Callable[[int, int], None]

# A GUI build has no console; without this every GDRE call would flash a console window on Windows.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def host_os() -> str:
    s = sys.platform
    if s.startswith("linux"):
        return "linux"
    if s == "darwin":
        return "macos"
    if s.startswith("win"):
        return "windows"
    raise GdreError(f"unsupported platform {s}")


def app_executable(app: Path) -> Path | None:
    """The program inside a macOS `.app` bundle, which is a folder that Finder and file dialogs show as one file."""
    macos = app / "Contents" / "MacOS"
    try:
        name = plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleExecutable")
    except (OSError, plistlib.InvalidFileException, ValueError):
        name = None
    if name and (macos / name).is_file():
        return macos / name
    files = sorted(f for f in macos.glob("*") if f.is_file()) if macos.is_dir() else []
    return files[0] if len(files) == 1 else None


def resolve_binary(path: Path, os_name: str) -> Path | None:
    """Accept the program itself, a macOS `.app` bundle, or the folder the release zip was unpacked into."""
    if path.is_file():
        return path
    if not path.is_dir():
        return None
    if path.suffix == ".app":
        return app_executable(path)
    if (inside := path / BINARY_NAMES[os_name]).is_file():
        return inside
    apps = sorted(path.glob("*.app"))
    return app_executable(apps[0]) if len(apps) == 1 else None


def make_executable(binary: Path) -> None:
    # zipfile does not restore the executable bit, so an archive unpacked by an earlier run may still lack it
    if host_os() != "windows" and not os.access(binary, os.X_OK):
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    new = base / "tesla-model-extractor" / "gdre"
    old = base / "tesla-view-extractor" / "gdre"  # cache location before the rename; reuse a download that is there
    return old if old.exists() and not new.exists() else new


def recovered_cache_root() -> Path:
    return cache_dir().parent / "recovered"


def recovered_cache_dir(source: Path, app_version: str | None = None) -> Path:
    """Where the desktop app keeps the recovery of a bundle, so reopening the same file skips GDRE.

    Returns `<root>/<key>/project`: the unpacked `godot_root` lands next to it in `<key>/`, so two bundles never
    share (and wrongly reuse) one extraction."""
    st = source.stat()
    key = hashlib.sha1(f"{source.name}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]
    name = f"{app_version}-{key}" if app_version else key
    return recovered_cache_root() / name / "project"


@dataclass
class Gdre:
    binary: Path
    version: str = GDRE_VERSION
    _proc: subprocess.Popen[str] | None = field(default=None, init=False, repr=False, compare=False)
    _cancelled: bool = field(default=False, init=False, repr=False, compare=False)

    # ---------- locating ----------
    @classmethod
    def locate(cls, explicit: str | None = None, allow_download: bool = True, progress: Progress | None = None) -> Gdre:
        """--gdre PATH → $GDRE_TOOLS → PATH → cache → download."""
        candidates: list[Path] = []
        if explicit:
            candidates.append(Path(explicit))
        if env := os.environ.get("GDRE_TOOLS"):
            candidates.append(Path(env))
        for name in ("gdre_tools", "gdre_tools.x86_64", "gdre_tools.exe"):
            if w := shutil.which(name):
                candidates.append(Path(w))
        os_name = host_os()
        candidates.append(cache_dir() / f"v{GDRE_VERSION}" / BINARY_NAMES[os_name])
        for c in candidates:
            if (binary := resolve_binary(c, os_name)) is not None:
                make_executable(binary)
                return cls(binary)
        if explicit:
            log.warning("GDRE Tools not found at %s", explicit)
        if not allow_download:
            where = f" at {explicit}" if explicit else ""
            raise GdreError(
                f"GDRE Tools not found{where}. Install it from https://github.com/GDRETools/gdsdecomp/releases and "
                "pass --gdre PATH (the program, or on macOS the Godot RE Tools app) or set $GDRE_TOOLS, or allow the "
                "download."
            )
        return cls(download(os_name, progress=progress))

    # ---------- running ----------
    def run(self, args: list[str], timeout: int = 3600) -> subprocess.CompletedProcess[str]:
        cmd = [str(self.binary), "--headless", *args]
        log.debug("running %s", " ".join(cmd))
        env = dict(os.environ)
        env.setdefault("XDG_DATA_HOME", str(cache_dir() / "xdg"))  # keep Godot's user:// out of the real home
        if self._cancelled:
            raise GdreCancelled("cancelled")
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=_NO_WINDOW,
        ) as proc:
            self._proc = proc
            try:
                out, err = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                raise subprocess.TimeoutExpired(cmd, timeout, out, err) from None
            finally:
                self._proc = None
        if self._cancelled:
            raise GdreCancelled("cancelled")
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

    def terminate(self) -> None:
        """Stop the running GDRE process (if any) and refuse further runs; safe to call from another thread."""
        self._cancelled = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def version_string(self) -> str:
        r = self.run(["--version"], timeout=120)
        for line in (r.stdout + r.stderr).splitlines():
            if "Godot RE Tools" in line:
                return line.strip()
        return f"exit {r.returncode}"

    def recover(self, source: Path, output: Path) -> Path:
        """Full project recovery of a PCK/APK/extracted `assets/godot` directory into `output`."""
        output.mkdir(parents=True, exist_ok=True)
        r = self.run([f"--recover={source}", f"--output={output}"])
        log_path = output / "tve-recover.log"
        log_path.write_text(r.stdout + "\n" + r.stderr)
        if r.returncode != 0 and not (output / "project.godot").exists():
            raise GdreError(f"gdre_tools --recover failed (exit {r.returncode}); see {log_path}")
        return output

    def bin_to_txt(self, src: Path, out_dir: Path) -> Path | None:
        """Convert one binary resource to text; returns the produced file (same base name) or None."""
        out_dir.mkdir(parents=True, exist_ok=True)
        r = self.run([f"--bin-to-txt={src}", f"--output={out_dir}"], timeout=600)
        produced = out_dir / src.name
        if produced.exists():
            return produced
        # GDRE may pick a different extension for the text form
        for cand in out_dir.glob(src.stem + ".*"):
            if cand.suffix in (".tres", ".tscn", ".material"):
                return cand
        log.warning("bin-to-txt produced nothing for %s: %s", src, (r.stderr or r.stdout)[-400:])
        return None

    def bin_to_txt_many(self, srcs: list[Path], out_dir: Path) -> None:
        """One GDRE process for many files (`--bin-to-txt` is repeatable). Files with equal names would collide → chunk them."""
        out_dir.mkdir(parents=True, exist_ok=True)
        pending = list(srcs)
        while pending:
            batch: list[Path] = []
            names: set[str] = set()
            rest: list[Path] = []
            for p in pending:
                if p.name in names:
                    rest.append(p)
                else:
                    names.add(p.name)
                    batch.append(p)
            r = self.run([f"--bin-to-txt={p}" for p in batch] + [f"--output={out_dir}"], timeout=1800)
            if r.returncode != 0:
                log.debug("bin-to-txt batch exit %s: %s", r.returncode, (r.stderr or r.stdout)[-400:])
            pending = rest


def download(
    os_name: str, version: str = GDRE_VERSION, dest: Path | None = None, progress: Progress | None = None
) -> Path:
    if version not in RELEASES or os_name not in RELEASES[version]:
        raise GdreError(f"no pinned GDRE release for {os_name} v{version}")
    dest = dest or (cache_dir() / f"v{version}")
    binary = dest / BINARY_NAMES[os_name]
    if binary.exists():
        make_executable(binary)
        return binary
    dest.mkdir(parents=True, exist_ok=True)
    url = URL.format(version=version, os=os_name)
    zip_path = dest / "gdre.zip"
    log.info("downloading GDRE Tools v%s for %s", version, os_name)
    with urllib.request.urlopen(url, timeout=120) as resp, open(zip_path, "wb") as out:  # noqa: S310 – pinned https URL
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    expected = RELEASES[version][os_name]
    if digest != expected:
        zip_path.unlink(missing_ok=True)
        raise GdreError(f"GDRE download checksum mismatch: {digest} != {expected}")
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest)
    zip_path.unlink()
    if not binary.exists():
        raise GdreError(f"downloaded archive did not contain {BINARY_NAMES[os_name]}")
    make_executable(binary)
    return binary


def machine_note() -> str:
    return f"{platform.system()} {platform.machine()}"
