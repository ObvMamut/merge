"""Plain concatenation of text files (like cat, but always newline-separated)."""

from __future__ import annotations

from pathlib import Path

from .kinds import ext_of
from .tools import MergeError


def is_text(path: Path) -> bool:
    with path.open("rb") as fh:
        return b"\x00" not in fh.read(8192)


def build(inputs: list[Path], out: Path, opts, ws) -> str:
    blank_line = ext_of(out) in {"md", "markdown", "rst", "org"}
    chunks: list[bytes] = []
    for n, p in enumerate(inputs):
        data = p.read_bytes()
        if b"\x00" in data:
            raise MergeError(f"{p.name} is binary; only text files can be joined into .{ext_of(out)}")
        if data and not data.endswith(b"\n"):
            data += b"\n"
        if n and blank_line and not chunks[-1].endswith(b"\n\n"):
            chunks.append(b"\n")
        if opts.header:
            chunks.append(f"# ==> {p.name} <==\n".encode())
        chunks.append(data)
    out.write_bytes(b"".join(chunks))
    return f"{len(inputs)} files"
