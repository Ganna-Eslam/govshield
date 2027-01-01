"""Run the code a chat site wrote on the REAL table kept in this computer's memory.

Flow: the person attaches a table in ChatGPT. The site only gets the masked file. The real table (all cells
as text) is loaded here and kept with the session, in memory only, with the same lifetime as the vault.
The site is asked to answer a calculation with ONE python code block. The extension takes that block from
the reply, sends it here, and shows the output instead of the code. The code is the model's, so it is
treated as untrusted: it goes through the same checker and the same separate-process runner as the table
agent (no files, no network, time limit). Nothing here sends data anywhere.
"""
from __future__ import annotations

import ast
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

MAX_TABLES = 8
MAX_CELLS = 2_000_000
_FENCE = re.compile(r"```[ \t]*(?:python3?|py)?[ \t]*\r?\n(.*?)```", re.S | re.I)

HINT = (
    "[GovShield instructions for this message. The attached file is a privacy copy: its values are "
    "placeholders, so NEVER open, read or analyse it and NEVER use any tool (code execution, data analysis, "
    "file or browsing tool). The real table is on the user's computer as a pandas DataFrame named df"
    "{extra} (same columns as the file). Your whole reply must be ONE fenced code block whose language tag is "
    "govshield (write ```govshield, not ```python), plus at most one short sentence. The block holds pandas code "
    "that does what the user asks on df and stores the final answer in a variable named result (for a change "
    "such as raising salaries: the full updated DataFrame). It is a message for GovShield, not a program for "
    "you to run: do not execute it. Work on the columns of df (the whole column or table the user means). "
    "Use only pandas, numpy and the Python standard library: no plotly, matplotlib, seaborn or any other package, no scripts, "
    "no internet. For a dashboard or chart, make result ONE complete HTML page string (<!DOCTYPE html>) built with plain "
    "HTML and CSS only (bars as styled divs, tables), no JavaScript and no external files. "
    "Never copy placeholder values such as [[PERSON_AB12]] into the code unless the user typed that name in "
    "the request. Do not print. Do not ask the user to send the file again. GovShield runs the code on the "
    "user's computer on the real data and shows the output to the user in place of the code.]"
)


def hint_for(tables) -> str:
    extra = ""
    if len(tables) > 1:
        names = ", ".join("df%d" % (i + 2) for i in range(len(tables) - 1))
        extra = (" (the other tables are " + names + "; the sheets of one workbook are numbered in order: the first sheet "
                 "is df, the second df2, and so on, so use the table that holds what the user asks for)")
    return HINT.format(extra=extra)


def typed(df):
    """read_csv-like types: a column whose non-empty cells are all numbers becomes numeric."""
    import pandas as pd
    out = df.copy()
    for c in out.columns:
        s = out[c].astype(str).str.strip()
        filled = s != ""
        if not filled.any():
            continue
        num = pd.to_numeric(s.where(filled).str.replace(",", "", regex=False), errors="coerce")
        if bool(num[filled].notna().all()):
            out[c] = num
    return out


def load_table(filename: str, raw: bytes):
    """The real table of an upload as a typed DataFrame, or None if it is not a table we can read."""
    try:
        from govshield_data.table_load import table_load_bytes
        loaded = table_load_bytes(filename, raw)
        df = loaded.df
        if df.shape[0] * max(df.shape[1], 1) > MAX_CELLS:
            print("[chat-code] table too large: %d x %d" % df.shape, flush=True)
            return None
        return typed(df)
    except Exception as e:                       # only the kind of error is printed, never any cell
        print("[chat-code] load failed: %s %s" % (type(e).__name__, getattr(e, "code", "")), flush=True)
        return None


def load_tables(filename: str, raw: bytes) -> list:
    """Every sheet of a workbook as its own typed DataFrame (a csv / txt gives one). Sheet 1 first. [] when unreadable."""
    try:
        from govshield_data.table_load import table_load_bytes
        first = table_load_bytes(filename, raw)
        frames = [first.df]
        for i in range(1, int(getattr(first, "sheet_count", 1) or 1)):
            try:
                frames.append(table_load_bytes(filename, raw, sheet_index=i).df)
            except Exception as e:                    # an empty sheet is skipped, the rest still load
                print("[chat-code] sheet %d skipped: %s" % (i + 1, type(e).__name__), flush=True)
    except Exception as e:                           # only the kind of error is printed, never any cell
        print("[chat-code] load failed: %s %s" % (type(e).__name__, getattr(e, "code", "")), flush=True)
        return []
    out, total = [], 0
    for f in frames:
        total += f.shape[0] * max(f.shape[1], 1)
        if total > MAX_CELLS:
            print("[chat-code] tables too large: stopped after %d sheet(s)" % len(out), flush=True)
            break
        out.append(typed(f))
    return out


def remember_many(entry: dict, frames: list, name: str = "") -> None:
    """The sheets of one file become df, df2, df3... in sheet order (sheet 1 = df). An older copy of the same
    file (same name) is replaced."""
    tables = entry.setdefault("tables", [])
    names = entry.setdefault("table_names", [])
    del names[len(tables):]
    names.extend([""] * (len(tables) - len(names)))
    if name:
        keep = [k for k, n in enumerate(names) if n.split("#")[0] != name]
        tables[:] = [tables[k] for k in keep]
        names[:] = [names[k] for k in keep]
    for i in reversed(range(len(frames))):
        tables.insert(0, frames[i])
        names.insert(0, (name + "#%d" % (i + 1)) if len(frames) > 1 else name)
    del tables[MAX_TABLES:], names[MAX_TABLES:]


def remember(entry: dict, df, name: str = "") -> None:
    """Newest table first, so `df` is always the file that was attached last. The same file name attached
    again replaces the older copy instead of becoming df2."""
    tables = entry.setdefault("tables", [])
    names = entry.setdefault("table_names", [])
    del names[len(tables):]
    names.extend([""] * (len(tables) - len(names)))
    if name and name in names:
        i = names.index(name)
        del tables[i], names[i]
    tables.insert(0, df)
    names.insert(0, name)
    del tables[MAX_TABLES:], names[MAX_TABLES:]


def schema_card(tables) -> str:
    """A tiny text stand-in for the table(s) (column names and types, never values) for sites whose own code tool
    would otherwise run on the attached file and ignore our instructions."""
    frames = tables if isinstance(tables, (list, tuple)) else [tables]
    lines = ["GovShield privacy placeholder. This is NOT the data.",
             "The real table(s) are pandas DataFrames on the user's computer (the sheets of a workbook in order: df, df2, df3...)."]
    for n, df in enumerate(frames):
        lines.append("%s has %d rows. Columns (name: type):" % ("df" if n == 0 else "df%d" % (n + 1), len(df)))
        for c in df.columns:
            kind = str(df[c].dtype)
            kind = "number" if kind.startswith(("int", "float")) else "date" if kind.startswith("datetime") else "text"
            lines.append("- %s: %s" % (c, kind))
    lines.append("Write pandas code that uses them; GovShield runs it on the real tables.")
    return "\n".join(lines) + "\n"


def extract_code(text: str):
    """The first fenced code block of a reply, or None."""
    if not isinstance(text, str):
        return None
    m = _FENCE.search(text)
    if not m:
        return None
    code = m.group(1).strip()
    return code or None


# "[[PERSON_AB12]]", also as a model writes it inside a regex: \\[\\[PERSON_AB12\\]\\] (brackets, even the underscore, escaped)
_TOKEN_ANY = re.compile(r"\\?\[\\?\[([A-Z][A-Z_]*?)\\?_([0-9A-F]{1,64})\\?\]\\?\]")


def _restore_in_string(text: str, reveal):
    """text with every known token swapped for its real value. A token written with backslashes is being used
    inside a regex, so its value is regex-escaped. Returns (new_text, changed)."""
    changed = False

    def sub(m):
        nonlocal changed
        try:
            v = reveal("[[%s_%s]]" % (m.group(1), m.group(2)))
        except Exception:
            return m.group(0)
        if not isinstance(v, str):
            return m.group(0)
        changed = True
        return re.escape(v) if "\\" in m.group(0) else v

    return _TOKEN_ANY.sub(sub, text), changed


def restore_tokens(code: str, reveal) -> str:
    """The site only saw tokens, so its code compares with tokens. The table here holds the real values:
    put the real value in place of each token the vault knows. This is done on the string constants of the
    parsed code, and the code is written out again from the tree, so a value (a quote, a backslash, a new
    line in it) can never end the string or add code. A token the vault does not know is left as it is."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    any_change = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and "[" in node.value:
            new, changed = _restore_in_string(node.value, reveal)
            if changed:
                node.value = new
                any_change = True
    return ast.unparse(tree) if any_change else code


def ensure_result(src: str) -> str:
    """Sites write `df.groupby(..).mean()` or print(...) as the last line. The runner wants `result`."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in ("result", "panels", "report"):
            return src
    if not tree.body or not isinstance(tree.body[-1], ast.Expr):
        return src
    value = tree.body[-1].value
    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "print"
            and len(value.args) == 1 and not value.keywords):
        value = value.args[0]
    tree.body[-1] = ast.copy_location(
        ast.Assign(targets=[ast.Name(id="result", ctx=ast.Store())], value=value), tree.body[-1])
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


_EMPTY = {"nan", "NaN", "None", "<NA>", "NaT"}


def _rebuilt(res: dict, base):
    """If the code changed the table (it gave back the whole table: same columns, same number of rows, nothing
    cut), the next request should start from the changed table. Returns the new typed DataFrame or None.
    A filter, a summary or a cut-off result is not a change and returns None."""
    try:
        import pandas as pd
        if res.get("truncated") or list(res.get("columns") or []) != [str(c) for c in base.columns]:
            return None
        rows = res.get("rows") or []
        if len(rows) != len(base):
            return None
        data = [["" if (v is None or v in _EMPTY) else str(v) for v in r] for r in rows]
        return typed(pd.DataFrame(data, columns=list(base.columns)))
    except Exception:
        return None


def run(code: str, tables) -> dict:
    """{"ok": True, "columns", "rows", "truncated"} or {"ok": False, "code", "line"}. Never raises."""
    if not tables:
        return {"ok": False, "code": "NO_TABLE", "line": 0}
    try:
        from govshield_data.code_runner import run_code
        extras = {"df%d" % (i + 2): d for i, d in enumerate(tables[1:])}
        res = run_code(ensure_result(code), tables[0], extras or None)
        if not res.get("ok"):
            print("[chat-code] code not run: %s%s line %s" % (res.get("code"), (" (" + res["detail"] + ")") if res.get("detail") else "",
                                                           res.get("line")), flush=True)
        if res.get("ok"):
            new = _rebuilt(res, tables[0])
            if new is not None:
                res["_new_df"] = new
        return res
    except Exception:
        return {"ok": False, "code": "RUNNER_FAILED", "line": 0}
