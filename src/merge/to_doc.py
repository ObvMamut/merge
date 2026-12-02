"""Documents: every input becomes a pandoc AST, the block lists are concatenated."""

from __future__ import annotations

import csv
import json
import re
import shutil
from functools import cache
from pathlib import Path
from urllib.parse import unquote

from PIL import Image
from pypdf import PdfReader

from .kinds import ext_of, input_kind
from .tools import MergeError, Workspace, need, rasterize_pdf, run, soffice_convert, warn
from .to_pdf import flatten_image
from .to_table import _cell_text, read_tables

READERS = {"md": "markdown", "markdown": "markdown", "html": "html", "htm": "html",
           "rst": "rst", "tex": "latex", "latex": "latex", "epub": "epub", "org": "org",
           "ipynb": "ipynb", "typ": "typst", "docx": "docx", "odt": "odt", "rtf": "rtf"}
WRITERS = {"docx": "docx", "odt": "odt", "md": "markdown", "markdown": "markdown",
           "html": "html5", "htm": "html5", "txt": "plain", "rst": "rst", "tex": "latex",
           "latex": "latex", "epub": "epub3", "pptx": "pptx", "rtf": "rtf", "org": "org"}
SLIDES = {"ppt", "pptx", "odp"}
TEXT_OUT = {"md", "markdown", "rst", "org", "txt", "tex", "latex"}
STANDALONE = {"html", "htm", "tex", "latex", "rtf"}
EMBEDDABLE = {"png", "jpg", "jpeg", "gif"}

_HTML_BREAK = {"t": "RawBlock", "c": ["html", '<div style="page-break-after: always"></div>']}
_LATEX_BREAK = {"t": "RawBlock", "c": ["latex", "\\newpage"]}
BREAKS = {
    "docx": {"t": "RawBlock", "c": ["openxml", '<w:p><w:r><w:br w:type="page"/></w:r></w:p>']},
    "html": _HTML_BREAK, "htm": _HTML_BREAK, "epub": _HTML_BREAK,
    "tex": _LATEX_BREAK, "latex": _LATEX_BREAK,
    "pptx": {"t": "HorizontalRule"},  # a rule starts a new slide
}


@cache
def api_version() -> list:
    return json.loads(run(["pandoc", "-f", "markdown", "-t", "json"], input=b"").stdout)[
        "pandoc-api-version"]


def _doc(blocks: list, meta: dict | None = None) -> dict:
    return {"pandoc-api-version": api_version(), "meta": meta or {}, "blocks": blocks}


def _str_inlines(text: str) -> list:
    inl: list = []
    for i, word in enumerate(text.split()):
        if i:
            inl.append({"t": "Space"})
        inl.append({"t": "Str", "c": word})
    return inl


def text_blocks(text: str) -> list:
    """Plain text -> line blocks, so line breaks and indentation survive."""
    text = text.replace("\r\n", "\n").replace("\f", "\n\n").strip("\n")
    blocks = []
    for para in re.split(r"\n[ \t]*\n", text):
        lines = []
        for line in para.split("\n"):
            line = line.expandtabs(4)
            indent = len(line) - len(line.lstrip(" "))
            inl = [{"t": "Str", "c": " " * indent}] if indent else []
            lines.append(inl + _str_inlines(line))
        if any(lines):
            blocks.append({"t": "LineBlock", "c": lines})
    return blocks


def _image_block(path: Path) -> dict:
    img = {"t": "Image", "c": [["", [], []], [], [str(path.resolve()), ""]]}
    return {"t": "Para", "c": [img]}


def _embeddable(path: Path, ws: Workspace) -> Path:
    """Formats Word/browsers all show, upright (EXIF rotation applied)."""
    with Image.open(path) as im:
        rotated = im.getexif().get(0x0112, 1) != 1
    return path if ext_of(path) in EMBEDDABLE and not rotated else flatten_image(path, ws)


def _images(paths: list[Path], sep: dict | None) -> list:
    blocks: list = []
    for i, p in enumerate(paths):
        if i and sep:
            blocks.append(sep)
        blocks.append(_image_block(p))
    return blocks


def _absolutize(node, base: Path) -> None:
    """Make relative image paths absolute so they still resolve after merging."""
    if isinstance(node, dict):
        if node.get("t") == "Image":
            target = node["c"][2]
            url = target[0]
            if url and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url) and not url.startswith("/"):
                candidate = (base / unquote(url)).resolve()
                if candidate.exists():
                    target[0] = str(candidate)
        for v in node.values():
            _absolutize(v, base)
    elif isinstance(node, list):
        for v in node:
            _absolutize(v, base)


def _image_nodes(node):
    if isinstance(node, dict):
        if node.get("t") == "Image":
            yield node
        for v in node.values():
            yield from _image_nodes(v)
    elif isinstance(node, list):
        for v in node:
            yield from _image_nodes(v)


def pandoc_read(path: Path, fmt: str, ws: Workspace) -> dict:
    proc = run(["pandoc", "-f", fmt, "-t", "json", f"--extract-media={ws.dir()}", path.resolve()],
               cwd=path.parent)
    doc = json.loads(proc.stdout)
    _absolutize(doc["blocks"], path.parent.resolve())
    return doc


def read_input(path: Path, opts, ws: Workspace, sep: dict | None) -> dict:
    ext = ext_of(path)
    kind = input_kind(path)
    if kind == "image":
        return _doc([_image_block(_embeddable(path, ws))])
    if ext == "txt":
        return _doc(text_blocks(path.read_bytes().decode("utf-8", errors="replace")))
    if ext in SLIDES:
        pages = rasterize_pdf(soffice_convert(path, "pdf", ws), ws, opts.dpi)
        return _doc(_images(pages, sep))
    if kind == "pdf":
        need("pdftotext")
        text = run(["pdftotext", "-enc", "UTF-8", path, "-"]).stdout.decode("utf-8", "replace")
        n_pages = len(PdfReader(path).pages)
        if len("".join(text.split())) < 5 * n_pages:
            warn(f"{path.name} has no text layer (scan?); inserted its pages as images")
            return _doc(_images(rasterize_pdf(path, ws, opts.dpi), sep))
        warn(f"{path.name}: only its text was kept (layout and pictures are dropped)")
        return _doc(text_blocks(text))
    if kind == "sheet":
        blocks = []
        for table in read_tables(path, opts, ws):
            tmp = ws.path(".csv")
            with tmp.open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(table.header)
                w.writerows([_cell_text(r.get(h)) for h in table.header] for r in table.rows)
            blocks += json.loads(run(["pandoc", "-f", "csv", "-t", "json", tmp]).stdout)["blocks"]
        return _doc(blocks)
    if ext in READERS:
        return pandoc_read(path, READERS[ext], ws)
    if kind == "doc":  # .doc, .wpd, .pages ... -> docx first
        return pandoc_read(soffice_convert(path, "docx", ws), "docx", ws)
    raise MergeError(f"{path.name}: can't be read as a document")


def _relocate_media(doc: dict, final: Path, ws: Workspace) -> None:
    """Text outputs reference images by path: keep temp images next to the output."""
    media = final.parent / f"{final.stem}_media"
    for node in _image_nodes(doc["blocks"]):
        target = node["c"][2]
        src = Path(target[0])
        if not src.is_absolute():
            continue
        if ws.contains(src):
            media.mkdir(exist_ok=True)
            dest = media / src.name
            n = 1
            while dest.exists() and dest.read_bytes() != src.read_bytes():
                n += 1
                dest = media / f"{src.stem}_{n}{src.suffix}"
            shutil.copyfile(src, dest)
            src = dest
        try:
            target[0] = str(src.relative_to(final.parent.resolve()))
        except ValueError:
            target[0] = str(src)


def build(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    need("pandoc")
    ext = ext_of(out)
    via_docx = ext == "odt" and not opts.no_break and len(inputs) > 1
    if via_docx and not shutil.which("soffice"):
        warn("LibreOffice is missing, so the .odt has no page breaks between inputs")
        via_docx = False
    layout_ext = "docx" if via_docx else ext
    sep = None if opts.no_break else BREAKS.get(layout_ext)

    # pages inside one input (scans, slides) are separated too; in pptx always, one slide each
    page_sep = BREAKS["pptx"] if layout_ext == "pptx" else sep
    docs = [read_input(p, opts, ws, page_sep) for p in inputs]
    meta: dict = {}
    blocks: list = []
    for i, d in enumerate(docs):
        for k, v in d.get("meta", {}).items():
            meta.setdefault(k, v)
        if i and sep:
            blocks.append(sep)
        blocks += d["blocks"]
    merged = _doc(blocks, meta)

    if ext in TEXT_OUT:
        _relocate_media(merged, Path(opts.output).expanduser().resolve(), ws)

    target = ws.path(".docx") if via_docx else out
    cmd = ["pandoc", "-f", "json", "-t", WRITERS[layout_ext], "-o", target, "--wrap=preserve"]
    if layout_ext in STANDALONE:
        cmd.append("--standalone")
    if layout_ext in ("html", "htm"):
        cmd.append("--embed-resources")
        if "title" not in meta and "pagetitle" not in meta:
            cmd += ["--metadata", f"pagetitle={Path(opts.output).stem}"]
    if opts.toc:
        cmd.append("--toc")
    run(cmd, input=json.dumps(merged).encode())
    if via_docx:
        shutil.move(str(soffice_convert(target, "odt", ws)), str(out))
    return f"{len(inputs)} documents"
