"""Advanced mode, step 1: decide whether a piece of model-written pandas code may run at all.

The code only ever sees a DataFrame called `df` (columns are the aliases col_1, col_2, ...) plus `pd`, `np`
and `math`. It must put its answer in a variable called `result`. This checker is a deny-by-default filter on
the syntax tree; the runner (code_runner.py) adds a second wall (restricted builtins, no network, time limit).
It protects against a model that hallucinates or is prompt-injected, not against a determined human attacker.
"""
from __future__ import annotations

import ast
import sys
from dataclasses import dataclass

MAX_CODE_CHARS = 40_000   # a dashboard page written as code is long

# Syntax is allowed by default. Only async code is refused (it needs an event loop, which is not available anyway);
# the real protection is in the names, attributes and imports below and in the separate, locked-down runner process.
FORBIDDEN_NODES = (ast.Await, ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith)

# `import x` is fine for these top-level modules only; the runner hands out cut-down copies of them
# Any standard-library module is fine EXCEPT the ones that touch files, the network, processes or the interpreter
# itself. pandas / numpy / math stay allowed. Third-party packages (plotly, matplotlib...) are not available here.
DENIED_MODULES = {"os", "sys", "subprocess", "socket", "ssl", "select", "selectors", "http", "urllib", "ftplib", "smtplib", "poplib", "imaplib",
    "telnetlib", "xmlrpc", "socketserver", "asyncio", "threading", "multiprocessing", "concurrent", "_thread", "shutil",
    "pathlib", "glob", "tempfile", "io", "builtins", "importlib", "ctypes", "pickle", "shelve", "marshal", "sqlite3",
    "dbm", "zipfile", "tarfile", "gzip", "bz2", "lzma", "inspect", "gc", "code", "codeop", "pdb", "runpy", "types",
    "signal", "resource", "pty", "fcntl", "termios", "webbrowser", "platform", "site", "sysconfig", "pkgutil",
    "zipimport", "logging", "ast", "dis", "trace", "tracemalloc", "atexit", "posix", "nt", "winreg", "msvcrt", "mmap",
    "fileinput", "linecache", "tokenize", "pydoc", "venv", "ensurepip", "distutils", "setuptools", "cgi", "cgitb",
    "wsgiref", "sched", "syslog", "pwd", "grp", "crypt", "readline", "curses", "tkinter", "turtle", "idlelib", "test",
    "unittest", "doctest", "timeit", "cProfile", "profile", "faulthandler", "weakref", "contextvars", "abc"}
ALLOWED_IMPORTS = {"pandas", "numpy"}


def _import_ok(name: str) -> bool:
    if not name or "." in name or name.startswith("_"):
        return False
    if name in ALLOWED_IMPORTS:
        return True
    return name in getattr(sys, "stdlib_module_names", frozenset()) and name not in DENIED_MODULES

# Names that reach files, the interpreter or arbitrary objects. Everything else is allowed.
FORBIDDEN_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "locals", "vars",
    "dir", "input", "breakpoint", "exit", "quit", "type", "super", "memoryview", "bytearray",
}
# harmless names a page/report often uses as its own variable (id, type, dir...). The runner does not hand out these
# builtins, so they are allowed ONLY when the code itself assigns them; reading them unassigned stays refused.
SOFT_NAMES = {"type", "dir", "input", "vars"}
# attributes that evaluate strings as code, leave the sandbox, or reach the operating system
FORBIDDEN_ATTRS = {
    "format_map", "eval", "plot", "system", "popen", "environ", "set_option", "option_context", "to_clipboard",
}
# names of pandas/numpy internals: they are only dangerous as a part of a module (pd.io, np.core...), while
# df.errors / row.options / df.core are just columns, so they are refused only when taken from a module name
MODULE_ATTRS = {"modules", "os", "sys", "subprocess", "io", "compat", "testing", "util", "api", "core", "errors", "options", "query"}
# writers: forbidden when they could write somewhere (a path / buffer / connection), fine when they just return text
DEST_WRITERS = {"to_csv", "to_json", "to_html", "to_latex", "to_markdown", "to_string", "to_xml", "to_excel",
                "to_parquet", "to_pickle", "to_sql", "to_hdf", "to_feather", "to_stata", "to_orc", "to_gbq", "to_records_file"}
TEXT_WRITERS = {"to_csv", "to_json", "to_html", "to_latex", "to_markdown", "to_string", "to_xml"}
DEST_KEYWORDS = {"path", "path_or_buf", "buf", "fname", "excel_writer", "con", "name", "filepath_or_buffer", "fp", "file"}


# methods a class may define (defining them reaches nothing; reading other __dunder__ attributes stays refused)
SAFE_DUNDER_DEFS = {"__init__", "__repr__", "__str__", "__len__", "__eq__", "__lt__", "__gt__", "__hash__", "__iter__",
                    "__next__", "__contains__", "__getitem__", "__call__", "__enter__", "__exit__", "__post_init__"}


def _private(name: str) -> bool:
    """__dunder__ and __private names stay forbidden; a single leading underscore (_a, _salary) is an ordinary variable."""
    return name.startswith("__")


def _plain_fields(t: str, depth: int = 0) -> bool:
    """a format string with only plain fields ({}, {0}, {name}, {:,.0f}), no {0.attr} or {0[key]}"""
    import string as _s
    if depth > 2:
        return False
    try:
        for _lit, field, spec, _conv in _s.Formatter().parse(t):
            if field is not None and ("." in field or "[" in field):
                return False
            if spec and not _plain_fields(spec, depth + 1):
                return False
    except ValueError:
        return True          # not a valid format string: .format() on it only raises, it cannot reach anything
    return True


@dataclass(frozen=True)
class CodeIssue:
    code: str          # stable machine code, never contains data
    line: int
    detail: str = ""   # the offending name / attribute / module (a word from the CODE, never a value of the data)


def check_code(src: str) -> list[CodeIssue]:
    """[] means the code may go to the runner. Anything else means it must not run."""
    if not isinstance(src, str) or not src.strip():
        return [CodeIssue("EMPTY_CODE", 0)]
    if len(src) > MAX_CODE_CHARS:
        return [CodeIssue("CODE_TOO_LONG", 0)]
    try:
        tree = ast.parse(src, mode="exec")
    except SyntaxError as exc:
        return [CodeIssue("SYNTAX_ERROR", int(exc.lineno or 0))]
    issues: list[CodeIssue] = []
    nodes = list(ast.walk(tree))
    # pd.api.types.is_numeric_dtype(...) and friends are plain type checks: allow `api` only as `<pd>.api.types`
    ok_api = {id(n.value) for n in nodes if isinstance(n, ast.Attribute) and n.attr == "types"
              and isinstance(n.value, ast.Attribute) and n.value.attr == "api"
              and isinstance(n.value.value, ast.Name) and n.value.value.id in ("pd", "pandas")}
    own = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} \
        | {n.arg for n in nodes if isinstance(n, ast.arg)}
    calls = {id(n.func): n for n in nodes if isinstance(n, ast.Call)}
    # type(x) with ONE argument only reports the class of x (the runner gives a one-argument version)
    type_calls = {id(n.func) for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                  and n.func.id == "type" and len(n.args) == 1 and not n.keywords}
    module_names = {"pd", "np", "pandas", "numpy"}
    for n in nodes:
        if isinstance(n, ast.Import):
            module_names.update((al.asname or al.name).split(".")[0] for al in n.names)
        elif isinstance(n, ast.ImportFrom):
            module_names.update(al.asname or al.name for al in n.names)

    def _from_module(v):
        while isinstance(v, ast.Attribute):
            v = v.value
        return isinstance(v, ast.Name) and v.id in module_names
    code_strings = [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str) and "{" in n.value]
    assigned_result = False
    assigned_panels = False

    def bad(code, line, detail=""):
        issues.append(CodeIssue(code, line, str(detail)[:40]))

    for node in nodes:
        line = int(getattr(node, "lineno", 0) or 0)
        if isinstance(node, FORBIDDEN_NODES):
            bad("FORBIDDEN_SYNTAX_" + type(node).__name__.upper(), line)
            continue
        if isinstance(node, ast.Name):
            one_arg_type = node.id == "type" and id(node) in type_calls
            if (node.id in FORBIDDEN_NAMES and not (node.id in SOFT_NAMES and node.id in own) and not one_arg_type) or _private(node.id):
                bad("FORBIDDEN_NAME", line, node.id)
            if isinstance(node.ctx, ast.Store) and node.id == "result":
                assigned_result = True
            if isinstance(node.ctx, ast.Store) and node.id in ("panels", "report"):
                assigned_panels = True
        elif isinstance(node, ast.FunctionDef):
            if (_private(node.name) and node.name not in SAFE_DUNDER_DEFS) or (node.name in FORBIDDEN_NAMES and node.name not in SOFT_NAMES):
                bad("FORBIDDEN_FUNCTION", line, node.name)
            for dec in node.decorator_list:           # a decorator is a call of something: only plain names, e.g. @staticmethod-like helpers
                if not isinstance(dec, ast.Name):
                    bad("FORBIDDEN_FUNCTION", line, "decorator")
        elif isinstance(node, ast.ClassDef):
            if _private(node.name):
                bad("FORBIDDEN_NAME", line, node.name)
        elif isinstance(node, ast.arg):
            if _private(node.arg) or (node.arg in FORBIDDEN_NAMES and node.arg not in SOFT_NAMES):
                bad("FORBIDDEN_NAME", line, node.arg)
        elif isinstance(node, ast.Import):
            for al in node.names:
                if not _import_ok(al.name):
                    bad("FORBIDDEN_IMPORT", line, al.name)
                if al.asname and (_private(al.asname) or al.asname in FORBIDDEN_NAMES):
                    bad("FORBIDDEN_NAME", line, al.asname)
        elif isinstance(node, ast.ImportFrom):
            if node.level or not _import_ok(node.module or "") or any(al.name == "*" or al.name.startswith("_") for al in node.names):
                bad("FORBIDDEN_IMPORT", line, node.module or "relative")
        elif isinstance(node, ast.With):
            for it in node.items:
                c = it.context_expr
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "open":
                    bad("FORBIDDEN_NAME", line, "open")
        elif isinstance(node, ast.Attribute):
            a = node.attr
            if a == "format":
                # .format(...) can read attributes of its arguments through a field like {0.__class__}. The template
                # comes from the code itself, so it is fine as long as no string in the code has such a field.
                if not all(_plain_fields(t) for t in code_strings):
                    bad("FORBIDDEN_ATTRIBUTE", line, "format")
            elif a == "api" and id(node) in ok_api:
                pass
            elif a == "query":
                # DataFrame.query evaluates a string; allow it only with a plain constant expression
                call = calls.get(id(node))
                arg = call.args[0] if call is not None and call.args else None
                if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                        and "__" not in arg.value and "@" not in arg.value and "`" not in arg.value):
                    bad("FORBIDDEN_ATTRIBUTE", line, a)
            elif a in MODULE_ATTRS:
                if _from_module(node.value):
                    bad("FORBIDDEN_ATTRIBUTE", line, a)
            elif a == "__name__":
                pass                      # the name of a class/function: just text
            elif a.startswith("__") or a in FORBIDDEN_ATTRS or a.startswith("read_"):
                bad("FORBIDDEN_ATTRIBUTE", line, a)
            elif a in DEST_WRITERS:
                call = calls.get(id(node))
                returns_text = (a in TEXT_WRITERS and call is not None and not call.args
                                and not any(k.arg is None or k.arg in DEST_KEYWORDS for k in call.keywords))
                if not returns_text:
                    bad("FORBIDDEN_ATTRIBUTE", line, a)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) > 100_000:
            bad("STRING_TOO_LONG", line)
    if not (assigned_result or assigned_panels):
        issues.append(CodeIssue("NO_RESULT", 0))
    return issues
