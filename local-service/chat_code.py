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

MAX_TABLES = 4
MAX_CELLS = 400_000
_FENCE = re.compile(r"```[ \t]*(?:python3?|py)?[ \t]*\r?\n(.*?)```", re.S | re.I)

HINT = (
    "\n\n[GovShield: IMPORTANT. The values in the attached file are masked placeholders, so do not try to "
    "read or compute from them. The real table is loaded on the user's computer as a pandas DataFrame named df"
    "{extra} (same columns as the file). For ANY request about the table (a calculation, a summary, a chart, "
    "or a change such as raising salaries by 20%), reply with ONE python code block that does it on df and "
    "puts the final answer in a variable named result (for a change: the full updated DataFrame). Only WRITE "
    "the code: do NOT run it yourself and do not use any code execution, analysis or file tool, because the "
    "file you can see holds placeholders only. Do not read files, do not print, and do not ask the user to "
    "send the file again. The code runs on the user's computer "
    "on the real data and its output is shown to the user in place of the code.]"
)


def hint_for(tables) -> str:
    extra = ""
    if len(tables) > 1:
        names = ", ".join("df%d" % (i + 2) for i in range(len(tables) - 1))
        extra = " (the other tables are " + names + ")"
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
        if res.get("ok"):
            new = _rebuilt(res, tables[0])
            if new is not None:
                res["_new_df"] = new
        return res
    except Exception:
        return {"ok": False, "code": "RUNNER_FAILED", "line": 0}
