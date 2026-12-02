"""Pack files and folders into zip/tar; input archives are unpacked and merged."""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

from .kinds import ext_of, input_kind
from .tools import MergeError, Workspace, natural_key, warn

TAR_MODES = {"tar": "w", "tar.gz": "w:gz", "tgz": "w:gz", "tar.bz2": "w:bz2",
             "tbz2": "w:bz2", "tar.xz": "w:xz", "txz": "w:xz"}


def safe_extract(path: Path, ws: Workspace) -> Path:
    dest = ws.dir()
    root = dest.resolve()
    try:
        if ext_of(path) == "zip":
            with zipfile.ZipFile(path) as zf:
                for name in zf.namelist():
                    if not (dest / name).resolve().is_relative_to(root):
                        raise MergeError(f"{path.name}: unsafe path in archive: {name}")
                zf.extractall(dest)
        else:
            with tarfile.open(path) as tf:
                tf.extractall(dest, filter="data")
    except tarfile.FilterError as exc:
        raise MergeError(f"{path.name}: unsafe entry in archive ({exc})")
    except (zipfile.BadZipFile, tarfile.TarError, EOFError) as exc:
        raise MergeError(f"{path.name}: damaged archive ({exc})")
    return dest


def build(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    final = Path(opts.output).expanduser().resolve()
    entries: dict[str, tuple[Path, str]] = {}  # arcname -> (source file, where it came from)

    def add(arc: str, src: Path, origin: str) -> None:
        if src.resolve() == final:
            return  # never pack an old copy of the output into itself
        if arc in entries:
            warn(f"{arc}: the copy from {origin} replaces the one from {entries[arc][1]}")
        entries[arc] = (src, origin)

    def add_tree(root: Path, prefix: str, origin: str) -> None:
        for f in sorted(root.rglob("*"), key=natural_key):
            if f.is_file():
                add(prefix + f.relative_to(root).as_posix(), f, origin)

    for p in inputs:
        if p.is_dir():
            add_tree(p, p.resolve().name + "/", p.name)
        elif input_kind(p) == "archive" and not opts.no_unpack:
            add_tree(safe_extract(p, ws), "", p.name)
        else:
            add(p.name, p, p.name)

    if not entries:
        raise MergeError("nothing to pack (the inputs are empty)")
    ext = ext_of(out)
    if ext == "zip":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            for arc, (src, _) in entries.items():
                zf.write(src, arc)
    else:
        with tarfile.open(out, TAR_MODES[ext]) as tf:
            for arc, (src, _) in entries.items():
                tf.add(src, arcname=arc, recursive=False)
    return f"{len(entries)} files"
