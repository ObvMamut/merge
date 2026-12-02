"""Anything printable -> PDF pages, concatenated."""

from __future__ import annotations

import shutil
from pathlib import Path

import img2pdf
import pikepdf
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

from .kinds import ext_of, input_kind
from .tools import MergeError, Workspace, need, run, soffice_convert, warn

Image.MAX_IMAGE_PIXELS = None  # these are your own files, not untrusted uploads

PAGE_MM = {"a4": (210, 297), "a3": (297, 420), "a5": (148, 210),
           "letter": (215.9, 279.4), "legal": (215.9, 355.6)}


# ------------------------------------------------------------------- images

def flatten_image(path: Path, ws: Workspace, bg=(255, 255, 255)) -> Path:
    """Apply EXIF rotation and drop transparency so any image becomes a plain PNG."""
    with Image.open(path) as src:
        dpi = src.info.get("dpi")
        im = ImageOps.exif_transpose(src)
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            im = Image.new("RGB", rgba.size, bg)
            im.paste(rgba, mask=rgba.getchannel("A"))
        elif im.mode not in ("RGB", "L", "1"):
            im = im.convert("RGB")
        out = ws.path(".png")
        im.save(out, dpi=dpi) if dpi else im.save(out)
    return out


def _layout(opts):
    if opts.page == "fit":
        return None
    w, h = PAGE_MM[opts.page]
    m = img2pdf.mm_to_pt(opts.margin)
    return img2pdf.get_layout_fun(
        pagesize=(img2pdf.mm_to_pt(w), img2pdf.mm_to_pt(h)), border=(m, m),
        fit=img2pdf.FitMode.into, auto_orient=True)


def image_to_pdf(path: Path, opts, ws: Workspace) -> Path:
    kwargs = {"rotation": img2pdf.Rotation.ifvalid}
    layout = _layout(opts)
    if layout:
        kwargs["layout_fun"] = layout
    try:
        data = img2pdf.convert(str(path), **kwargs)
    except (img2pdf.AlphaChannelError, img2pdf.ImageOpenError,
            img2pdf.UnsupportedColorspaceError, img2pdf.JpegColorspaceError):
        data = img2pdf.convert(str(flatten_image(path, ws)), **kwargs)
    out = ws.path(".pdf")
    out.write_bytes(data)
    return out


# ------------------------------------------------------------ text formats

def _html_to_pdf(src: Path, out: Path) -> None:
    if shutil.which("wkhtmltopdf"):
        run(["wkhtmltopdf", "--quiet", "--enable-local-file-access", src, out])
        return
    browser = need("chromium", "chromium-browser", "google-chrome")
    run([browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={out}", src.resolve().as_uri()])


def _latex_to_pdf(src: Path, ws: Workspace) -> Path:
    need("xelatex")
    outdir = ws.dir()
    run(["xelatex", "-interaction=nonstopmode", "-halt-on-error",
         f"-output-directory={outdir}", src.name], cwd=src.parent)
    return outdir / (src.stem + ".pdf")


def text_to_pdf(path: Path, ws: Workspace) -> Path:
    ext = ext_of(path)
    if ext == "txt":
        return soffice_convert(path, "pdf", ws)
    out = ws.path(".pdf")
    if ext in ("html", "htm"):
        _html_to_pdf(path, out)
        return out
    if ext in ("tex", "latex") and "\\documentclass" in path.read_text(errors="replace"):
        return _latex_to_pdf(path, ws)
    need("pandoc")
    need("xelatex")
    run(["pandoc", path.resolve(), "-o", out, "--pdf-engine=xelatex",
         "-V", "geometry:margin=2.5cm", f"--resource-path={path.parent.resolve()}"],
        cwd=path.parent)
    return out


# --------------------------------------------------------------- dispatch

def to_pdf_file(path: Path, opts, ws: Workspace) -> Path:
    """Turn one input into a PDF file (the input itself if it already is one)."""
    kind = input_kind(path)
    if kind == "pdf":
        return path
    if kind == "image":
        return image_to_pdf(path, opts, ws)
    if kind in ("doc", "sheet"):
        return soffice_convert(path, "pdf", ws)
    if kind == "text":
        return text_to_pdf(path, ws)
    raise MergeError(f"{path.name}: can't turn {kind} into PDF pages")


def open_pdf(pdf: Path, ws: Workspace, label: str) -> PdfReader:
    """Open a PDF; owner-password-only (restricted) files are decrypted via qpdf."""
    try:
        with pikepdf.open(pdf) as doc:
            if doc.is_encrypted:
                plain = ws.path(".pdf")
                doc.save(plain)
                pdf = plain
    except pikepdf.PasswordError:
        raise MergeError(f"{label} is password-protected; decrypt it first "
                         "(qpdf --password=... --decrypt in.pdf out.pdf)")
    except pikepdf.PdfError as exc:
        raise MergeError(f"{label}: not a readable PDF ({exc})")
    try:
        return PdfReader(pdf)
    except (PdfReadError, ValueError, OSError) as exc:
        raise MergeError(f"{label}: not a readable PDF ({exc})")


def collect(inputs: list[Path], opts, ws: Workspace) -> PdfWriter:
    writer = PdfWriter()
    bookmark = len(inputs) > 1
    for path in inputs:
        pdf = to_pdf_file(path, opts, ws)
        reader = open_pdf(pdf, ws, path.name)
        label = path.stem if bookmark and input_kind(path) != "image" else None
        try:
            writer.append(reader, outline_item=label)
        except (PdfReadError, ValueError, KeyError) as exc:
            raise MergeError(f"{path.name}: damaged PDF ({exc})")
    if not writer.pages:
        raise MergeError("the inputs produced no pages")
    return writer


def build(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    writer = collect(inputs, opts, ws)
    with out.open("wb") as fh:
        writer.write(fh)
    return f"{len(writer.pages)} pages"


def split_targets(pattern: Path, count: int, opts, inputs: list[Path]) -> list[Path]:
    targets = [pattern.with_name(pattern.name % n) for n in range(1, count + 1)]
    if len(set(targets)) != len(targets):
        raise MergeError(f"{pattern.name}: the pattern gives the same name to several pages")
    clash = [t for t in targets if t.exists()]
    if clash and not opts.force:
        raise MergeError(f"{clash[0]} exists; use -f to overwrite")
    in_res = {p.resolve() for p in inputs}
    for t in targets:
        if t.resolve() in in_res:
            raise MergeError(f"{t} is also an input; pick another output pattern")
    return targets


def build_split(inputs: list[Path], pattern: Path, opts, ws: Workspace) -> list[Path]:
    writer = collect(inputs, opts, ws)
    targets = split_targets(pattern, len(writer.pages), opts, inputs)
    for page, target in zip(writer.pages, targets):
        single = PdfWriter()
        single.add_page(page)
        with target.open("wb") as fh:
            single.write(fh)
    if len(targets) == 1:
        warn("only one page was produced")
    return targets
