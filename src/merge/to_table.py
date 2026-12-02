"""Tables (csv/tsv/xlsx/ods) and structured data (json/jsonl/yaml)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .kinds import ext_of, input_kind
from .tools import MergeError, Workspace, soffice_convert, warn


@dataclass
class Table:
    name: str
    header: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    typed: bool = False  # values already have real types (xlsx, json)


# ------------------------------------------------------------------ reading

def _dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result = []
    for i, n in enumerate(names):
        n = n or f"column{i + 1}"
        if n in seen:
            seen[n] += 1
            n = f"{n}_{seen[n]}"
        else:
            seen[n] = 1
        result.append(n)
    return result


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def read_csv(path: Path) -> Table:
    text = _decode(path.read_bytes())
    if ext_of(path) == "tsv":
        delim = "\t"
    else:  # French/European exports use ';' -- pick whatever the header line uses most
        first = text.split("\n", 1)[0]
        delim = max([",", ";", "\t", "|"], key=first.count)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
    if not rows:
        return Table(path.name)
    header = _dedupe([h.strip() for h in rows[0]])
    records = []
    for r in rows[1:]:
        while len(r) > len(header):
            header.append(f"column{len(header) + 1}")
        records.append(dict(zip(header, r)))
    return Table(path.name, header, records)


def read_xlsx(path: Path, label: str, all_sheets: bool) -> list[Table]:
    import openpyxl
    from openpyxl.utils.exceptions import InvalidFileException
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
        raise MergeError(f"{label}: can't read spreadsheet ({exc})")
    tables = []
    sheets = wb.worksheets if all_sheets else wb.worksheets[:1]
    for sheet in sheets:
        rows = [r for r in sheet.iter_rows(values_only=True)
                if any(v not in (None, "") for v in r)]
        name = f"{label}:{sheet.title}" if all_sheets else label
        if not rows:
            tables.append(Table(name, typed=True))
            continue
        head = list(rows[0])
        while head and head[-1] in (None, ""):
            head.pop()
        header = _dedupe(["" if h is None else str(h).strip() for h in head])
        records = []
        for r in rows[1:]:
            r = list(r)
            while len(r) > len(header) and r[-1] in (None, ""):
                r.pop()
            while len(r) > len(header):
                header.append(f"column{len(header) + 1}")
            records.append(dict(zip(header, r)))
        tables.append(Table(name, header, records, typed=True))
    wb.close()
    return tables


def load_data(path: Path):
    text = _decode(path.read_bytes())
    ext = ext_of(path)
    try:
        if ext in ("jsonl", "ndjson"):
            return [json.loads(line) for line in text.splitlines() if line.strip()]
        if ext == "json":
            return json.loads(text)
        docs = [d for d in yaml.safe_load_all(text) if d is not None]
        return docs[0] if len(docs) == 1 else docs
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise MergeError(f"{path.name}: invalid {ext.upper()} ({exc})")


def data_to_table(obj, name: str) -> Table:
    if isinstance(obj, dict):
        obj = [obj]
    if not isinstance(obj, list) or not all(isinstance(r, dict) for r in obj):
        raise MergeError(f"{name}: needs a list of objects to become table rows")
    header: list[str] = []
    for r in obj:
        header += [str(k) for k in r if str(k) not in header]
    rows = [{str(k): v for k, v in r.items()} for r in obj]
    return Table(name, header, rows, typed=True)


def read_tables(path: Path, opts, ws: Workspace) -> list[Table]:
    ext = ext_of(path)
    if ext in ("csv", "tsv"):
        return [read_csv(path)]
    if ext in ("xlsx", "xlsm"):
        return read_xlsx(path, path.name, opts.all_sheets)
    if ext in ("xls", "ods"):
        return read_xlsx(soffice_convert(path, "xlsx", ws), path.name, opts.all_sheets)
    if input_kind(path) == "data":
        return [data_to_table(load_data(path), path.name)]
    raise MergeError(f"{path.name}: not a table")


# ------------------------------------------------------------------ writing

_INT = re.compile(r"-?(0|[1-9]\d{0,14})")
_FLOAT = re.compile(r"-?(0|[1-9]\d*)\.\d+")


def _typed(value):
    """CSV text -> number where it is unambiguous (keeps '01234', '3,14' as text)."""
    if isinstance(value, str):
        v = value.strip()
        if _INT.fullmatch(v):
            return int(v)
        if _FLOAT.fullmatch(v):
            return float(v)
    return value


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _sheet_title(name: str, used: set[str]) -> str:
    """'jan.csv' -> 'jan'; 'book.xlsx:Sheet2' -> 'book-Sheet2'; Excel-safe and unique."""
    file, _, sheet = name.partition(":")
    base = Path(file).stem + (f"-{sheet}" if sheet else "")
    base = re.sub(r"[\[\]:*?/\\]", "_", base)[:31] or "Sheet"
    title, n = base, 1
    while title.lower() in used:
        n += 1
        title = f"{base[:28]}_{n}"
    used.add(title.lower())
    return title


def _write_xlsx(sheets: list[tuple[str, list[str], list[list]]], out: Path) -> None:
    import openpyxl
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, header, rows in sheets:
        sh = wb.create_sheet(title)
        sh.append(header)
        for cell in sh[1]:
            cell.font = Font(bold=True)
        widths = [len(str(h)) for h in header]
        for row in rows:
            clean = []
            for i, v in enumerate(row):
                if isinstance(v, (dict, list)):
                    v = json.dumps(v, ensure_ascii=False, default=str)
                if isinstance(v, str):
                    v = ILLEGAL_CHARACTERS_RE.sub("", v)
                if i < len(widths):
                    widths[i] = max(widths[i], min(len(_cell_text(v)), 60))
                clean.append(v)
            sh.append(clean)
        if header:
            sh.freeze_panes = "A2"
            sh.auto_filter.ref = sh.dimensions
        for i, w in enumerate(widths, 1):
            sh.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w + 2
    wb.save(out)


def _row_values(table: Table, header: list[str], source: bool, typed: bool) -> list[list]:
    rows = []
    for r in table.rows:
        vals = [r.get(h) for h in header]
        if typed and not table.typed:
            vals = [_typed(v) for v in vals]
        rows.append(([table.name] if source else []) + vals)
    return rows


def build_table(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    ext = ext_of(out)
    tables = [t for p in inputs for t in read_tables(p, opts, ws)]
    src = ["source"] if opts.source_col else []
    spreadsheet = ext in ("xlsx", "ods")

    if opts.sheets and not spreadsheet:
        warn("--sheets only applies to .xlsx/.ods; rows are appended instead")
    if opts.sheets and spreadsheet:
        used: set[str] = set()
        sheets = [(_sheet_title(t.name, used), src + t.header,
                   _row_values(t, t.header, opts.source_col, True)) for t in tables]
        total = sum(len(t.rows) for t in tables)
    else:
        header: list[str] = []
        for t in tables:
            header += [h for h in t.header if h not in header]
        rows = [row for t in tables for row in _row_values(t, header, opts.source_col, spreadsheet)]
        sheets = [("Merged", src + header, rows)]
        total = len(rows)

    if spreadsheet:
        target = out if ext == "xlsx" else ws.path(".xlsx")
        _write_xlsx(sheets, target)
        if ext == "ods":
            shutil.move(str(soffice_convert(target, "ods", ws)), str(out))
    else:
        _, header, rows = sheets[0]
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, delimiter="\t" if ext == "tsv" else ",")
            w.writerow(header)
            w.writerows([_cell_text(v) for v in row] for row in rows)
    return f"{total} rows" + (f", {len(sheets)} sheets" if len(sheets) > 1 else "")


# --------------------------------------------------------------------- data

def deep_merge(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        merged = dict(a)
        for k, v in b.items():
            merged[k] = deep_merge(merged[k], v) if k in merged else v
        return merged
    if isinstance(a, list) and isinstance(b, list):
        return a + b
    return b


def build_data(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    ext = ext_of(out)
    objs = []
    for p in inputs:
        if input_kind(p) == "data":
            objs.append((p.name, load_data(p)))
        else:
            for t in read_tables(p, opts, ws):
                rows = [{h: r.get(h) for h in t.header} for r in t.rows]
                if opts.source_col:
                    rows = [{"source": t.name, **r} for r in rows]
                objs.append((t.name, rows))
    kinds = {type(o).__name__ for _, o in objs}
    if not all(isinstance(o, (dict, list)) for _, o in objs) or kinds == {"dict", "list"}:
        first_dict = next(n for n, o in objs if isinstance(o, dict)) if "dict" in kinds else "?"
        first_list = next(n for n, o in objs if isinstance(o, list)) if "list" in kinds else "?"
        raise MergeError(f"can't merge an object ({first_dict}) with a list ({first_list}); "
                         "inputs must all be objects or all be lists")
    merged = objs[0][1]
    for _, o in objs[1:]:
        merged = deep_merge(merged, o)

    if ext in ("jsonl", "ndjson"):
        items = merged if isinstance(merged, list) else [merged]
        out.write_text("".join(json.dumps(i, ensure_ascii=False, default=str) + "\n"
                               for i in items), encoding="utf-8")
    elif ext == "json":
        out.write_text(json.dumps(merged, ensure_ascii=False, indent=2, default=str) + "\n",
                       encoding="utf-8")
    else:
        out.write_text(yaml.safe_dump(merged, allow_unicode=True, sort_keys=False),
                       encoding="utf-8")
    return f"{len(merged)} {'items' if isinstance(merged, list) else 'keys'}"


def build(inputs: list[Path], out: Path, opts, ws: Workspace) -> str:
    if ext_of(out) in ("json", "jsonl", "ndjson", "yaml", "yml"):
        return build_data(inputs, out, opts, ws)
    return build_table(inputs, out, opts, ws)
