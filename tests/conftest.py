"""Fixtures are generated at test time so the repo holds no binary files."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image


def needs(*tools: str):
    missing = [t for t in tools if not shutil.which(t)]
    return pytest.mark.skipif(bool(missing), reason=f"missing tool(s): {', '.join(missing)}")


def merge(*args, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run the CLI exactly as a user would (python -m merge ...)."""
    return subprocess.run([sys.executable, "-m", "merge", *map(str, args)],
                          cwd=cwd, capture_output=True, text=True)


def ok(*args, cwd: Path | None = None) -> subprocess.CompletedProcess:
    proc = merge(*args, cwd=cwd)
    assert proc.returncode == 0, f"exit {proc.returncode}\nstdout:{proc.stdout}\nstderr:{proc.stderr}"
    return proc


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json",
                          "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def streams(path: Path, kind: str) -> list[dict]:
    return [s for s in probe(path)["streams"] if s["codec_type"] == kind]


class Maker:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def _p(self, name: str) -> Path:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def image(self, name: str, size=(200, 100), color="red", mode="RGB") -> Path:
        p = self._p(name)
        Image.new(mode, size, color).save(p)
        return p

    def pdf(self, name: str, pages: int = 1, size=(300, 400)) -> Path:
        p = self._p(name)
        frames = [Image.new("RGB", size, c) for c in ["white", "gray", "black"] * pages][:pages]
        frames[0].save(p, save_all=True, append_images=frames[1:], resolution=72)
        return p

    def text_pdf(self, name: str, text: str) -> Path:
        """A real one-page PDF with extractable text (hand-built, no tools needed)."""
        content = f"BT /F1 14 Tf 20 100 Td ({text}) Tj ET".encode()
        objs = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        data, offsets = b"%PDF-1.4\n", []
        for i, obj in enumerate(objs, 1):
            offsets.append(len(data))
            data += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
        xref = len(data)
        data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        data += b"".join(b"%010d 00000 n \n" % off for off in offsets)
        data += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
        return self.bytes(name, data)

    def text(self, name: str, content: str) -> Path:
        p = self._p(name)
        p.write_text(content, encoding="utf-8")
        return p

    def bytes(self, name: str, content: bytes) -> Path:
        p = self._p(name)
        p.write_bytes(content)
        return p

    def csv(self, name: str, rows: list[list], delimiter: str = ",") -> Path:
        p = self._p(name)
        with p.open("w", newline="", encoding="utf-8") as fh:
            csv.writer(fh, delimiter=delimiter).writerows(rows)
        return p

    def json(self, name: str, obj) -> Path:
        p = self._p(name)
        p.write_text(json.dumps(obj), encoding="utf-8")
        return p

    def docx(self, name: str, markdown: str) -> Path:
        src = self.text(name + ".src.md", markdown)
        p = self._p(name)
        subprocess.run(["pandoc", str(src), "-o", str(p)], check=True)
        src.unlink()
        return p

    def video(self, name: str, seconds: float = 1.0, size=(320, 240), audio: bool = True) -> Path:
        p = self._p(name)
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
               "-i", f"testsrc=size={size[0]}x{size[1]}:rate=25:duration={seconds}"]
        if audio:
            cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
        cmd += ["-pix_fmt", "yuv420p", str(p)]
        subprocess.run(cmd, check=True)
        return p

    def audio(self, name: str, seconds: float = 1.0, freq: int = 440) -> Path:
        p = self._p(name)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                        "-i", f"sine=frequency={freq}:duration={seconds}", str(p)], check=True)
        return p


@pytest.fixture
def make(tmp_path: Path) -> Maker:
    return Maker(tmp_path / "in")


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d
