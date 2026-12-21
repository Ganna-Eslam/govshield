"""Load a user table (CSV / XLSX / TXT) for the data engine.

Contract (Person 2 -> Person 4):
    table_load(path)            -> LoadedTable
    table_load_bytes(name, raw) -> LoadedTable   (for Streamlit / API uploads, nothing written to disk)

LoadedTable.df is a pandas DataFrame where EVERY cell is a str and an empty cell is "" (never NaN),
the same shape as pd.read_csv(path, dtype=str, keep_default_na=False). The engine parses numbers,
dates and percents itself, so this module never converts values.

Rules:
- The file passes guards.file_validator first (size, magic bytes, password, ZIP/XLSX bombs).
- Too many rows or sheets: the file is refused, never truncated (fail-closed).
- Error messages hold counts and kinds only, never a cell value, a header or a sheet name.
- Real sheet names are not exposed: sheets are called Sheet_1, Sheet_2, ...
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import os
from dataclasses import dataclass, field

import pandas as pd

from core.config import POLICY

ENCODINGS = ("utf-8-sig", "utf-8", "cp1256")   # BOM first, then plain UTF-8, then Arabic Windows
DELIMITERS = ",;\t|"
SNIFF_CHARS = 64 * 1024


class TableLoadError(ValueError):
    """A short reason with no values from the file in it."""


@dataclass
class LoadedTable:
    df: pd.DataFrame = field(repr=False)     # repr=False: a printed LoadedTable never shows values
    file_type: str                           # "csv" | "txt" | "xlsx"
    encoding: str | None                     # text files only
    delimiter: str | None                    # text files only
    sheet: str | None                        # "Sheet_N" for xlsx
    sheet_count: int
    n_rows: int
    n_cols: int
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- entry points

def table_load(path: str, sheet_index: int = 0) -> LoadedTable:
    with open(path, "rb") as f:
        raw = f.read()
    return table_load_bytes(os.path.basename(path), raw, sheet_index=sheet_index)


def table_load_bytes(filename: str, raw: bytes, sheet_index: int = 0) -> LoadedTable:
    from guards.file_validator import validate_file_before_read

    ext = validate_file_before_read(filename, raw)    # raises GovShieldError subclasses
    if ext in (".csv", ".txt"):
        return _load_text(raw, ext[1:])
    if ext == ".xlsx":
        return _load_xlsx(raw, sheet_index)
    raise TableLoadError(f"{ext} is not a table format (use CSV, TXT or XLSX)")


# ---------------------------------------------------------------- text (CSV / TXT)

def _decode(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8"), "utf-8-sig"
    for enc in ENCODINGS[1:]:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise TableLoadError("unknown text encoding (use UTF-8 or Windows-1256)")


def _delimiter(text: str, file_type: str) -> str:
    sample = text[:SNIFF_CHARS]
    try:
        return csv.Sniffer().sniff(sample, delimiters=DELIMITERS).delimiter
    except csv.Error:
        first = sample.splitlines()[0] if sample else ""
        if file_type == "txt" and "\t" in first:
            return "\t"
        if "," in first:
            return ","
        if file_type == "csv":
            return ","            # a one-column CSV is still a table
        raise TableLoadError("this text file is not a table (no column separator found)")


def _load_text(raw: bytes, file_type: str) -> LoadedTable:
    text, enc = _decode(raw)
    if not text.strip():
        raise TableLoadError("the file has no data")
    sep = _delimiter(text, file_type)
    try:
        # header=None: pandas would silently rename a duplicate header "x" to "x.1"
        grid = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, sep=sep,
                           header=None, skip_blank_lines=True)
    except (pd.errors.ParserError, pd.errors.EmptyDataError):
        raise TableLoadError("rows have a different number of columns than the header") from None
    df = pd.DataFrame(grid.iloc[1:].values, columns=list(grid.iloc[0]), dtype=str)
    df, warnings = _clean(df, POLICY.max_csv_rows)
    return LoadedTable(df, file_type, enc, sep, None, 1, len(df), df.shape[1], warnings)


# ---------------------------------------------------------------- XLSX

def _cell_text(v) -> str:
    """Excel cell -> text, without changing what the user typed."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))                       # 9000.0 -> "9000"
    if isinstance(v, _dt.datetime):
        return v.date().isoformat() if v.time() == _dt.time(0) else v.isoformat(sep=" ")
    if isinstance(v, (_dt.date, _dt.time)):
        return v.isoformat()
    return str(v)


def _load_xlsx(raw: bytes, sheet_index: int) -> LoadedTable:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:
        raise TableLoadError("the Excel file is corrupted or unreadable") from None
    try:
        sheets = wb.worksheets
        if len(sheets) > POLICY.max_xlsx_sheets:
            raise TableLoadError(f"{len(sheets)} sheets, the limit is {POLICY.max_xlsx_sheets}")
        if not 0 <= sheet_index < len(sheets):
            raise TableLoadError(f"sheet {sheet_index + 1} does not exist (the file has {len(sheets)})")
        ws = sheets[sheet_index]

        warnings: list[str] = []
        rows = []
        limit = POLICY.max_xlsx_rows_per_sheet + 1          # + header row
        for row in ws.iter_rows(values_only=True):
            rows.append([_cell_text(v) for v in row])
            if len(rows) > limit + 1:                       # stop reading early, refuse below
                break
        n_sheets = len(sheets)
    finally:
        wb.close()

    rows = [r for r in rows if any(c.strip() for c in r)]   # drop fully empty rows
    if not rows:
        raise TableLoadError("the sheet has no data")
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    df = pd.DataFrame(rows[1:], columns=rows[0], dtype=str)
    df, more = _clean(df, POLICY.max_xlsx_rows_per_sheet)
    warnings += more
    return LoadedTable(df, "xlsx", None, None, f"Sheet_{sheet_index + 1}", n_sheets,
                       len(df), df.shape[1], warnings)


# ---------------------------------------------------------------- shared checks

def _clean(df: pd.DataFrame, max_rows: int) -> tuple[pd.DataFrame, list[str]]:
    warnings: list[str] = []

    # drop columns that have no header and no data (trailing commas, empty Excel columns)
    headers = [str(c).strip() for c in df.columns]
    keep = []
    for i, h in enumerate(headers):
        unnamed = not h
        if unnamed and not df.iloc[:, i].astype(str).str.strip().any():
            continue
        if unnamed:
            raise TableLoadError(f"column {i + 1} has data but no header")
        keep.append(i)
    if len(keep) < len(headers):
        warnings.append(f"{len(headers) - len(keep)} empty column(s) removed")
    df = df.iloc[:, keep]
    df.columns = [headers[i] for i in keep]

    if df.shape[1] == 0:
        raise TableLoadError("the table has no columns")
    if len(set(df.columns)) != df.shape[1]:
        raise TableLoadError("two or more columns have the same header")

    df = df.astype(str)
    filled = pd.concat([df.iloc[:, i].str.strip().ne("") for i in range(df.shape[1])], axis=1).any(axis=1)
    df = df[filled]                                                          # drop empty rows (vectorised)
    if len(df) > max_rows:
        raise TableLoadError(f"{len(df)} rows, the limit is {max_rows}")   # refuse, never truncate
    if len(df) == 0:
        raise TableLoadError("the table has a header but no rows")

    df = df.reset_index(drop=True)
    return df, warnings
