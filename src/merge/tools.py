"""Running external programs, temp workspace, shared conversions."""

from __future__ import annotations

import itertools
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VERBOSE = False


class MergeError(Exception):
    """A problem with the request (bad input, unsupported combination)."""

    exit_code = 1


class ToolError(MergeError):
    """An external program failed."""

    exit_code = 2


def warn(msg: str) -> None:
    print(f"merge: warning: {msg}", file=sys.stderr)


def info(msg: str) -> None:
    if VERBOSE:
        print(f"merge: {msg}", file=sys.stderr)


def need(*tools: str) -> str:
    """Return the first of ``tools`` found on PATH, or fail naming it."""
    for tool in tools:
        found = shutil.which(tool)
        if found:
            return found
    raise MergeError(f"this conversion needs `{tools[0]}`, which is not installed")


def run(cmd: list[str | Path], *, cwd: Path | None = None,
        input: bytes | None = None) -> subprocess.CompletedProcess:
    args = [str(c) for c in cmd]
    if VERBOSE:
        print("+ " + shlex.join(args), file=sys.stderr)
    try:
        proc = subprocess.run(args, cwd=cwd, input=input, capture_output=True)
    except FileNotFoundError:
        raise MergeError(f"this conversion needs `{args[0]}`, which is not installed")
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="replace").strip().splitlines()
        tail = "\n".join("    " + line for line in err[-15:]) or "    (no output)"
        raise ToolError(f"{Path(args[0]).name} failed (exit {proc.returncode}):\n{tail}")
    return proc


def natural_key(path: Path | str) -> list:
    """Sort key so that '2.jpg' comes before '10.jpg'."""
    return [int(t) if t.isdigit() else t.lower()
            for t in re.split(r"(\d+)", str(path))]


class Workspace:
    """A private temp directory for intermediate files, removed afterwards."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="merge-")
        self.root = Path(self._tmp.name)
        self._n = itertools.count(1)

    def path(self, suffix: str = "", stem: str = "f") -> Path:
        return self.root / f"{stem}{next(self._n)}{suffix}"

    def dir(self) -> Path:
        d = self.path()
        d.mkdir()
        return d

    def contains(self, p: Path | str) -> bool:
        try:
            Path(p).resolve().relative_to(self.root.resolve())
            return True
        except ValueError:
            return False

    def close(self) -> None:
        self._tmp.cleanup()

    def __enter__(self) -> "Workspace":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# ---------------------------------------------------------------- conversions

_LO_PROFILE = Path.home() / ".cache" / "merge" / "libreoffice-profile"


def soffice_convert(src: Path, fmt: str, ws: Workspace) -> Path:
    """Convert with headless LibreOffice. ``fmt`` is a target extension or filter spec.

    A dedicated profile keeps this working while your own LibreOffice is open.
    """
    exe = need("soffice", "libreoffice")
    outdir = ws.dir()
    _LO_PROFILE.mkdir(parents=True, exist_ok=True)
    run([exe, f"-env:UserInstallation={_LO_PROFILE.as_uri()}", "--headless",
         "--convert-to", fmt, "--outdir", outdir, src])
    ext = fmt.split(":")[0]
    produced = sorted(outdir.glob(f"*.{ext}"))
    if not produced:
        raise ToolError(f"LibreOffice could not convert {src.name} to {ext}")
    return produced[0]


def rasterize_pdf(pdf: Path, ws: Workspace, dpi: int) -> list[Path]:
    """Render every PDF page to PNG, in page order."""
    need("pdftoppm")
    outdir = ws.dir()
    run(["pdftoppm", "-r", str(dpi), "-png", pdf, outdir / "page"])
    pages = sorted(outdir.glob("page*.png"), key=natural_key)
    if not pages:
        raise ToolError(f"pdftoppm produced no pages for {pdf.name}")
    return pages


def ffprobe(path: Path) -> dict:
    need("ffprobe")
    proc = run(["ffprobe", "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", path])
    return json.loads(proc.stdout)


def media_duration(path: Path) -> float:
    info_ = ffprobe(path)
    try:
        return float(info_["format"]["duration"])
    except (KeyError, ValueError):
        raise MergeError(f"can't determine the duration of {path.name}")


def has_stream(path: Path, codec_type: str) -> bool:
    return any(s.get("codec_type") == codec_type
               for s in ffprobe(path).get("streams", []))
