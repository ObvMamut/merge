"""What each file is (by extension) and which outputs accept which inputs.

The ROUTES table is the single source of truth for: input validation, the error
message for unsupported combinations, ``--dry-run`` descriptions and ``--formats``.
"""

from __future__ import annotations

from pathlib import Path

INPUT_KINDS: dict[str, set[str]] = {
    "image": {"jpg", "jpeg", "jfif", "png", "webp", "bmp", "tif", "tiff", "gif",
              "avif", "jp2", "ppm", "pgm", "pbm", "ico", "tga"},
    "pdf": {"pdf"},
    "doc": {"doc", "docx", "odt", "rtf", "ppt", "pptx", "odp", "pages", "wpd"},
    "text": {"md", "markdown", "html", "htm", "txt", "rst", "tex", "latex", "epub",
             "org", "ipynb", "typ"},
    "sheet": {"csv", "tsv", "xlsx", "xlsm", "xls", "ods"},
    "data": {"json", "jsonl", "ndjson", "yaml", "yml"},
    "audio": {"mp3", "wav", "flac", "ogg", "oga", "opus", "m4a", "aac", "wma",
              "aiff", "aif"},
    "video": {"mp4", "mkv", "webm", "mov", "avi", "m4v", "flv", "wmv", "mpg",
              "mpeg", "ts", "3gp"},
    "archive": {"zip", "tar", "tar.gz", "tgz", "tar.bz2", "tbz2", "tar.xz", "txz"},
}

OUTPUT_KINDS: dict[str, set[str]] = {
    "pdf": {"pdf"},
    "image": {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"},
    "gif": {"gif"},
    "video": {"mp4", "mkv", "webm", "mov", "avi", "m4v"},
    "audio": {"mp3", "wav", "flac", "ogg", "oga", "opus", "m4a", "aac", "aiff"},
    "doc": {"docx", "odt", "md", "markdown", "html", "htm", "txt", "rst", "tex",
            "latex", "epub", "pptx", "rtf", "org"},
    "table": {"csv", "tsv", "xlsx", "ods"},
    "data": {"json", "jsonl", "ndjson", "yaml", "yml"},
    "archive": INPUT_KINDS["archive"],
}

# output kind -> input kind -> what happens to that input
ROUTES: dict[str, dict[str, str]] = {
    "pdf": {
        "image": "placed on a page (img2pdf; A4-fitted by default)",
        "pdf": "pages appended as-is",
        "doc": "converted with LibreOffice",
        "sheet": "converted with LibreOffice",
        "text": "rendered (pandoc+xelatex; html via wkhtmltopdf; txt via LibreOffice)",
    },
    "image": {
        "image": "used as a frame",
        "pdf": "pages rasterized (pdftoppm)",
        "doc": "converted to PDF, pages rasterized",
        "sheet": "converted to PDF, pages rasterized",
        "text": "rendered to PDF, pages rasterized",
    },
    "gif": {
        "image": "used as a frame",
        "pdf": "pages rasterized as frames",
        "doc": "pages rasterized as frames",
        "text": "pages rasterized as frames",
        "video": "frames sampled (ffmpeg)",
    },
    "video": {
        "video": "re-encoded to the common canvas",
        "image": "held on screen for --duration seconds",
        "pdf": "each page held for --duration seconds",
        "doc": "each page held for --duration seconds",
        "text": "each page held for --duration seconds",
        "audio": "added to the soundtrack",
    },
    "audio": {
        "audio": "decoded and resampled",
        "video": "audio track extracted",
    },
    "doc": {
        "text": "read by pandoc",
        "doc": "read by pandoc (old formats via LibreOffice; slides as page images)",
        "image": "embedded as a figure",
        "pdf": "text extracted (scans: embedded as page images)",
        "sheet": "inserted as a table",
    },
    "table": {
        "sheet": "rows read",
        "data": "records read as rows",
    },
    "data": {
        "data": "parsed",
        "sheet": "rows read as records",
    },
    "archive": {kind: ("unpacked and merged" if kind == "archive" else "packed")
                for kind in [*INPUT_KINDS, "other", "dir"]},
    "cat": {kind: "concatenated as text" for kind in [*INPUT_KINDS, "other"]},
}

JOINS: dict[str, str] = {
    "pdf": "all pages concatenated into one PDF",
    "image": "frames combined by --layout (multi-page for .tif; one file each for a %d pattern)",
    "gif": "frames animated (--delay ms each)",
    "video": "segments concatenated; audio inputs become the soundtrack",
    "audio": "tracks concatenated (--mix overlays, --crossfade blends)",
    "doc": "documents concatenated by pandoc (page break between inputs)",
    "table": "rows appended under the union of headers (--sheets: one sheet each)",
    "data": "objects deep-merged / arrays concatenated",
    "archive": "everything packed into one archive",
    "cat": "files concatenated verbatim",
}

# plain-text formats where same-extension inputs are joined verbatim instead of via pandoc
VERBATIM_TEXT = {"txt", "md", "markdown", "rst", "org"}


def ext_of(path: str | Path) -> str:
    """Lower-case extension without the dot; understands .tar.gz and friends."""
    name = Path(path).name.lower()
    for double in ("tar.gz", "tar.bz2", "tar.xz"):
        if name.endswith("." + double):
            return double
    suffix = Path(name).suffix
    return suffix[1:] if suffix else ""


def input_kind(path: str | Path) -> str:
    path = Path(path)
    if path.is_dir():
        return "dir"
    ext = ext_of(path)
    for kind, exts in INPUT_KINDS.items():
        if ext in exts:
            return kind
    return "other"


def output_kind(path: str | Path) -> str:
    ext = ext_of(path)
    for kind, exts in OUTPUT_KINDS.items():
        if ext in exts:
            return kind
    return "cat"


def outputs_accepting(kind: str) -> list[str]:
    """Output extensions that accept a given input kind (for error messages)."""
    exts: list[str] = []
    for out_kind, accepted in ROUTES.items():
        if kind in accepted and out_kind in OUTPUT_KINDS:
            exts.extend(sorted(OUTPUT_KINDS[out_kind]))
    return exts
