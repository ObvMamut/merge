"""Command line: merge [-i] INPUT... -o OUTPUT [options]."""

from __future__ import annotations

import argparse
import importlib
import shlex
import shutil
import sys
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

from . import tools
from .kinds import (INPUT_KINDS, JOINS, OUTPUT_KINDS, ROUTES, VERBATIM_TEXT, ext_of,
                    input_kind, output_kind, outputs_accepting)
from .tools import MergeError, Workspace, natural_key, warn

EXAMPLES = """\
examples:
  merge 1.jpg 2.jpg -o out.pdf            photos -> one PDF (A4 pages)
  merge -i scans/ -o homework.pdf         every file in a folder, natural order
  merge a.pdf b.docx c.png -o all.pdf     mixed documents -> one PDF
  merge book.pdf -o page_%02d.png         split a PDF into page images
  merge a.png b.png -o strip.png --layout horizontal
  merge *.jpg -o anim.gif --delay 300     images -> animated GIF
  merge c1.mp4 c2.mov -o film.mp4         join videos (any size/codec)
  merge *.jpg song.mp3 -o show.mp4 --fit-audio   photo slideshow with music
  merge a.mp3 b.wav -o mix.mp3 --crossfade 2
  merge notes.md report.docx -o all.docx  combine documents
  merge jan.csv feb.xlsx -o year.xlsx --sheets
  merge a.json b.yaml -o merged.json      deep-merge config/data files
  merge src/ notes.zip -o bundle.zip      pack folders, merge archives
  merge -o out.pdf                        no inputs: pick files from a menu (in a terminal)

The output extension decides what happens. Run `merge --formats` for the full matrix.
"""

BUILDERS = {
    "pdf": "to_pdf", "image": "to_image", "gif": "to_image", "video": "to_av",
    "audio": "to_av", "doc": "to_doc", "table": "to_table", "data": "to_table",
    "archive": "to_archive", "cat": "to_cat",
}

DOCTOR = [
    ("ffmpeg", "audio, video, GIF from video"),
    ("ffprobe", "audio, video"),
    ("pandoc", "documents (docx/md/html/epub/...), markdown -> PDF"),
    ("soffice", "office files (doc/docx/odt/ppt/xls/ods...) -> PDF/tables"),
    ("pdftoppm", "PDF pages -> images/video/GIF"),
    ("pdftotext", "PDF -> document text"),
    ("xelatex", "markdown/LaTeX -> PDF"),
    ("wkhtmltopdf", "HTML -> PDF (chromium is the fallback)"),
    ("chromium", "HTML -> PDF fallback"),
]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="merge",
        description="Merge any files into any format. The output extension decides how.",
        epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("inputs", nargs="*", metavar="INPUT",
                   help="files or folders, in order (folders expand to their files); "
                        "none, in a terminal, opens a picker for this folder's files")
    p.add_argument("-i", "--input", action="store_true",
                   help="optional marker before the inputs (merge -i a b -o out)")
    p.add_argument("-o", "--output", metavar="OUTPUT",
                   help="output file; its extension picks the format. "
                        "A %%d pattern (page_%%02d.png) writes one file per page/image")
    p.add_argument("-f", "--force", action="store_true", help="overwrite existing output")
    p.add_argument("-n", "--dry-run", action="store_true", help="show the plan, write nothing")
    p.add_argument("-v", "--verbose", action="store_true", help="print external commands")
    p.add_argument("--sort", choices=["none", "natural", "name", "mtime"], default="none",
                   help="reorder inputs (default: the order given)")
    p.add_argument("--formats", action="store_true", help="list supported conversions")
    p.add_argument("--doctor", action="store_true", help="check the external tools")
    p.add_argument("--version", action="version", version=f"merge {version('merge')}")

    g = p.add_argument_group("PDF output")
    g.add_argument("--page", choices=["a4", "a3", "a5", "letter", "legal", "fit"], default="a4",
                   help="page size for images (default a4; fit = exact image size)")
    g.add_argument("--margin", type=float, default=10.0, metavar="MM",
                   help="margin around images on sized pages (default 10)")

    g = p.add_argument_group("image output")
    g.add_argument("--layout", choices=["vertical", "horizontal", "grid"],
                   help="how to combine into one image (default vertical; "
                        ".tif defaults to multi-page)")
    g.add_argument("--cols", type=int, metavar="N", help="grid columns (default: square-ish)")
    g.add_argument("--gap", type=int, default=0, metavar="PX", help="space between images")
    g.add_argument("--bg", metavar="COLOR",
                   help="background/padding colour, or 'transparent' "
                        "(default white; black for video letterboxing)")
    g.add_argument("--no-resize", action="store_true",
                   help="keep original sizes instead of matching widths/heights")
    g.add_argument("--dpi", type=int, default=150, help="resolution when rendering pages (default 150)")
    g.add_argument("--quality", type=int, default=92, help="JPEG/WebP quality (default 92)")

    g = p.add_argument_group("GIF / animation")
    g.add_argument("--delay", type=int, default=500, metavar="MS",
                   help="time per image frame in ms (default 500)")
    g.add_argument("--loop", type=int, default=0, metavar="N",
                   help="repeat count, 0 = forever (default 0)")
    g.add_argument("--animate", action="store_true", help="make an animated .webp")
    g.add_argument("--width", type=int, default=640, metavar="PX",
                   help="max GIF width when video is involved (default 640)")

    g = p.add_argument_group("video output")
    g.add_argument("--duration", type=float, default=3.0, metavar="S",
                   help="seconds per still image/page (default 3)")
    g.add_argument("--size", metavar="WxH", help="canvas size (default: first visual input)")
    g.add_argument("--fps", type=float, help="frame rate (default 30; GIF from video 12)")
    g.add_argument("--fit-audio", action="store_true",
                   help="stretch still images so the video lasts as long as the audio")

    g = p.add_argument_group("audio output")
    g.add_argument("--mix", action="store_true", help="overlay tracks instead of joining them")
    g.add_argument("--crossfade", type=float, default=0.0, metavar="S",
                   help="crossfade seconds between consecutive tracks")

    g = p.add_argument_group("document output")
    g.add_argument("--no-break", action="store_true", help="no page break between inputs")
    g.add_argument("--toc", action="store_true", help="add a table of contents")

    g = p.add_argument_group("table / data output")
    g.add_argument("--source-col", action="store_true",
                   help="add a 'source' column with each row's file name")
    g.add_argument("--sheets", action="store_true",
                   help="xlsx/ods: one sheet per input instead of appending rows")
    g.add_argument("--all-sheets", action="store_true",
                   help="read every sheet of spreadsheet inputs (default: first)")

    g = p.add_argument_group("archive / text output")
    g.add_argument("--no-unpack", action="store_true",
                   help="store input archives as files instead of merging their contents")
    g.add_argument("--header", action="store_true",
                   help="text concatenation: put '# ==> name <==' before each file")
    return p


def _strip_input_markers(argv: list[str]) -> list[str]:
    """`-i` only marks where inputs start; drop it so the input order is preserved."""
    result: list[str] = []
    for i, tok in enumerate(argv):
        if tok == "--":
            return result + argv[i:]
        if tok in ("-i", "--input"):
            continue
        if tok.startswith("--input="):
            result.append(tok.split("=", 1)[1])
            continue
        result.append(tok)
    return result


# ------------------------------------------------------------------ planning

def effective_kind(output: Path, inputs: list[Path], opts) -> str:
    kind = output_kind(output)
    ext = ext_of(output)
    if kind == "doc" and ext in VERBATIM_TEXT and inputs and all(
            ext_of(i) == ext or (ext == "txt" and input_kind(i) == "other") for i in inputs):
        return "cat"  # e.g. a.txt b.txt -> c.txt is a plain concatenation
    if kind == "image" and ext == "webp" and opts.animate:
        return "gif"
    return kind


def _accepts(out_kind: str, path: Path) -> bool:
    kind = input_kind(path)
    if out_kind == "cat":
        from .to_cat import is_text
        return is_text(path)
    return kind in ROUTES[out_kind]


def expand_inputs(raw: list[str], output: Path, opts) -> list[Path]:
    out_kind = output_kind(output)
    result: list[Path] = []
    for item in raw:
        p = Path(item).expanduser()
        if not p.exists():
            raise MergeError(f"no such file or folder: {item}")
        if p.is_dir() and out_kind != "archive":
            children = sorted((c for c in p.iterdir()
                               if c.is_file() and not c.name.startswith(".")), key=natural_key)
            usable = [c for c in children if _accepts(out_kind, c)]
            if len(usable) < len(children):
                warn(f"{item}: skipped {len(children) - len(usable)} file(s) "
                     f"that can't go into .{ext_of(output)}")
            if not usable:
                raise MergeError(f"{item}: no files that can go into .{ext_of(output)}")
            result.extend(usable)
        else:
            result.append(p)
    if opts.sort == "natural":
        result.sort(key=natural_key)
    elif opts.sort == "name":
        result.sort(key=lambda q: str(q).lower())
    elif opts.sort == "mtime":
        result.sort(key=lambda q: q.stat().st_mtime)
    return result


def _pickable(output: Path) -> Callable[[Path], bool]:
    """Which files the picker offers for ``output``: what a folder input would use, plus
    any text file for .txt (effective_kind joins those verbatim)."""
    kind = output_kind(output)

    def accepts(path: Path) -> bool:
        if _accepts(kind, path):
            return True
        if kind == "doc" and ext_of(output) == "txt" and input_kind(path) == "other":
            from .to_cat import is_text
            return is_text(path)
        return False
    return accepts


def pick_inputs(opts) -> list[str] | None:
    """No inputs in a terminal: pick them from a menu, then ask for -o if it is missing."""
    from .pick import run_picker
    output = Path(opts.output).expanduser() if opts.output else None
    picked = run_picker(Path("."), output,
                        _pickable(output) if output else (lambda path: True))
    if not picked:
        return None
    if output is None:
        try:
            opts.output = input("output file: ").strip()
        except EOFError:
            return None
        if not opts.output:
            return None
    print(f"merge: picked {len(picked)}: {shlex.join(map(str, picked))}", file=sys.stderr)
    return [str(p) for p in picked]


def validate(inputs: list[Path], output: Path, out_kind: str, opts) -> None:
    ext = ext_of(output)
    if not ext:
        raise MergeError(f"{output}: the output needs an extension (e.g. .pdf, .png, .mp4)")
    accepted = ROUTES[out_kind]
    for p in inputs:
        kind = input_kind(p)
        if kind in accepted:
            continue
        if kind == "other":
            raise MergeError(f"{p.name}: unknown file type; it can't go into .{ext}")
        label = "a folder" if kind == "dir" else f"{kind}"
        others = ", ".join(outputs_accepting(kind)) or "none"
        raise MergeError(f"{p.name} is {label}, which can't go into .{ext}. "
                         f"Outputs that accept {kind}: {others}")

    split = "%" in output.name
    if split:
        if out_kind not in ("image", "pdf"):
            raise MergeError("a %d output pattern works only for image or PDF outputs")
        try:
            output.name % 1
        except (TypeError, ValueError):
            raise MergeError(f"{output.name}: bad pattern; use one %d, e.g. page_%02d.png")
    if not output.parent.exists():
        raise MergeError(f"output directory does not exist: {output.parent}")
    out_res = output.resolve()
    for p in inputs:
        if p.resolve() == out_res:
            raise MergeError(f"{output} is also an input; pick another output name")
    if not split and output.exists() and not opts.force:
        raise MergeError(f"{output} exists; use -f to overwrite")


def describe(inputs: list[Path], output: Path, out_kind: str) -> str:
    lines = [f"{output} <- {len(inputs)} input(s)"]
    routes = ROUTES[out_kind]
    for n, p in enumerate(inputs, 1):
        kind = input_kind(p)
        lines.append(f"  {n}. {p} [{kind}] {routes.get(kind, '')}")
    lines.append(f"  then: {JOINS[out_kind]}")
    return "\n".join(lines)


def print_formats() -> None:
    print("Output extension -> accepted inputs\n")
    for kind, routes in ROUTES.items():
        exts = sorted(OUTPUT_KINDS.get(kind, [])) or ["any other extension (text files)"]
        print(f"{', '.join('.' + e if '.' not in e and ' ' not in e else e for e in exts)}")
        print(f"  joins: {JOINS[kind]}")
        for in_kind, how in routes.items():
            if in_kind in ("other", "dir"):
                continue
            sample = ", ".join(sorted(INPUT_KINDS[in_kind])[:8])
            print(f"  {in_kind:<7} ({sample}...): {how}")
        print()
    print(f"Same-extension {', '.join(sorted(VERBATIM_TEXT))} files are joined verbatim.")


def doctor() -> int:
    missing = 0
    for tool, purpose in DOCTOR:
        found = shutil.which(tool)
        missing += not found
        print(f"  {'ok ' if found else 'MISSING'}  {tool:<12} {purpose}")
    print("\nall tools present" if not missing else f"\n{missing} tool(s) missing; "
          "only the conversions that need them are affected")
    return 0


# ---------------------------------------------------------------------- main

def run(opts, raw_inputs: list[str]) -> int:
    output = Path(opts.output).expanduser()
    inputs = expand_inputs(raw_inputs, output, opts)
    out_kind = effective_kind(output, inputs, opts)
    validate(inputs, output, out_kind, opts)

    if opts.dry_run:
        print(describe(inputs, output, out_kind))
        return 0

    builder = importlib.import_module(f"merge.{BUILDERS[out_kind]}")
    with Workspace() as ws:
        if "%" in output.name:
            written = builder.build_split(inputs, output, opts, ws)
            print(f"wrote {len(written)} files: {written[0]} ... {written[-1]}"
                  if len(written) > 1 else f"wrote {written[0]}")
            return 0
        tmp_out = ws.path("." + ext_of(output), stem="result")
        detail = builder.build(inputs, tmp_out, opts, ws)
        shutil.move(str(tmp_out), str(output))
    size = output.stat().st_size
    human = next(f"{size / 1024**i:.1f} {u}" for i, u in enumerate(["B", "KB", "MB", "GB"])
                 if size < 1024 ** (i + 1) or u == "GB")
    print(f"wrote {output} ({detail + ', ' if detail else ''}{human})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    opts = parser.parse_intermixed_args(_strip_input_markers(
        sys.argv[1:] if argv is None else argv))
    tools.VERBOSE = opts.verbose
    if opts.formats:
        print_formats()
        return 0
    if opts.doctor:
        return doctor()
    picking = not opts.inputs and sys.stdin.isatty() and sys.stdout.isatty()
    if not opts.output and not picking:
        parser.error("the following arguments are required: -o/--output")
    if not opts.inputs and not picking:
        parser.error("no inputs given")
    try:
        inputs = pick_inputs(opts) if picking else opts.inputs
        if inputs is None:
            print("merge: cancelled", file=sys.stderr)
            return 130
        return run(opts, inputs)
    except MergeError as exc:
        print(f"merge: error: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        return 130
