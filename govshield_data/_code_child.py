# Runs inside the child process only. Never imported by the service.
import json
import math
import pickle
import re
import sys
import traceback


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_ICONS = {"money", "people", "chart", "cart", "calendar", "place", "star", "warning", "time", "building", "percent",
          "trophy", "health", "school", "box", "up", "down", "target", "phone", "mail"}
_GUESS = (("money", ("salary", "pay", "cost", "price", "revenue", "budget", "sales", "income", "amount", "\u0645\u0631\u062a\u0628", "\u0631\u0627\u062a\u0628", "\u0645\u064a\u0632\u0627\u0646", "\u0645\u0628\u0644\u063a", "\u062a\u0643\u0644\u0641", "\u0633\u0639\u0631", "\u0645\u0628\u064a\u0639", "\u0625\u064a\u0631\u0627\u062f", "\u0627\u064a\u0631\u0627\u062f", "\u062f\u062e\u0644", "\u0645\u0635\u0631\u0648\u0641", "\u0625\u062c\u0645\u0627\u0644\u064a")),
          ("place", ("city", "region", "governorate", "country", "address", "\u0645\u062d\u0627\u0641\u0638", "\u0645\u062f\u064a\u0646", "\u0639\u0646\u0648\u0627\u0646", "\u0645\u0646\u0637\u0642")),
          ("people", ("employee", "people", "staff", "count", "customers", "\u0645\u0648\u0638\u0641", "\u0639\u062f\u062f", "\u0639\u0645\u0644\u0627\u0621", "\u0623\u0634\u062e\u0627\u0635", "\u0627\u0634\u062e\u0627\u0635")),
          ("calendar", ("date", "month", "year", "day", "\u062a\u0627\u0631\u064a\u062e", "\u0634\u0647\u0631", "\u0633\u0646\u0629", "\u064a\u0648\u0645")),
          ("percent", ("percent", "rate", "ratio", "\u0646\u0633\u0628", "\u0645\u0639\u062f\u0644")),
          ("building", ("department", "company", "branch", "\u0642\u0633\u0645", "\u0625\u062f\u0627\u0631", "\u0627\u062f\u0627\u0631", "\u0641\u0631\u0639", "\u0634\u0631\u0643")),
          ("trophy", ("top", "best", "\u0623\u0639\u0644\u0649", "\u0627\u0639\u0644\u0649", "\u0623\u0643\u0628\u0631", "\u0627\u0643\u0628\u0631")))


def _clean_style(raw):
    """Only a small, validated set of look-and-feel options ever leaves the child (no free text, no code)."""
    out = {}
    if not isinstance(raw, dict):
        return out
    th = raw.get("theme")
    if isinstance(th, str) and th.strip().lower() in ("dark", "light"):
        out["theme"] = th.strip().lower()
    for k in ("accent", "background"):
        v = raw.get(k)
        if isinstance(v, str) and _HEX.match(v.strip()):
            out[k] = v.strip().lower()
    cols = raw.get("colors")
    if isinstance(cols, (list, tuple)):
        ok = [c.strip().lower() for c in cols if isinstance(c, str) and _HEX.match(c.strip())][:8]
        if ok:
            out["colors"] = ok
    if isinstance(raw.get("icons"), bool):
        out["icons"] = raw["icons"]
    n = raw.get("columns")
    if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 3:
        out["columns"] = n
    return out


def _icon_for(name, title, auto):
    if isinstance(name, str) and name.strip().lower() in _ICONS:
        return name.strip().lower()
    if not auto:
        return ""
    low = str(title).lower()
    for icon, words in _GUESS:
        if any(w in low for w in words):
            return icon
    return "chart"


def main():
    tmpdir, max_rows, max_cols = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    import socket
    import numpy
    import pandas

    def _blocked(*a, **k):
        raise OSError("network disabled")

    class _NoSocket(socket.socket):
        def __init__(self, *a, **k):
            raise OSError("network disabled")

    socket.socket = _NoSocket
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked
    socket.gethostbyname = _blocked

    def ns(mod, names):
        class _NS:  # a plain object that exposes only the listed names
            pass
        o = _NS()
        for n in names:
            if hasattr(mod, n):
                setattr(o, n, getattr(mod, n))
        return o

    import types as _types

    def ns_all(mod, deny):
        """everything public in the module except files, options and sub-modules (the checker also refuses those names)"""
        return ns(mod, [n for n in dir(mod) if not n.startswith("_") and n not in deny
                        and not isinstance(getattr(mod, n), _types.ModuleType)])

    pd = ns_all(pandas, {"eval", "options", "set_option", "get_option", "reset_option", "describe_option", "option_context",
                         "ExcelWriter", "ExcelFile", "HDFStore", "show_versions", "test", "read_csv", "read_excel",
                         "read_json", "read_pickle", "read_parquet", "read_feather", "read_hdf", "read_sql", "read_html",
                         "read_xml", "read_clipboard", "read_table", "read_fwf", "read_orc", "read_sas", "read_spss",
                         "read_stata", "read_sql_query", "read_sql_table", "read_gbq"})
    pd.api = _types.SimpleNamespace(types=ns_all(pandas.api.types, set()))   # pd.api.types.is_numeric_dtype(...) and friends
    np = ns_all(numpy, {"load", "loads", "save", "savez", "savez_compressed", "savetxt", "loadtxt", "genfromtxt", "fromfile",
                        "fromregex", "memmap", "DataSource", "show_config", "show_runtime", "get_include", "test",
                        "set_printoptions", "seterrcall", "geterrcall", "setbufsize", "getbufsize", "frombuffer", "recfromcsv",
                        "recfromtxt", "ndfromtxt", "mafromtxt", "lookfor", "info", "source", "who", "fromstring"})
    mathns = ns(math, [n for n in dir(math) if not n.startswith("_")])

    import importlib
    import types

    def plain(mod):                      # a stdlib module without its sub-modules (so no way to reach os/sys)
        o = ns(mod, [n for n in dir(mod) if not n.startswith("_") and not isinstance(getattr(mod, n), types.ModuleType)])
        return o

    PURE = ["statistics", "datetime", "re", "collections", "itertools", "functools", "decimal", "fractions", "string",
            "difflib", "heapq", "bisect", "operator", "random", "calendar", "unicodedata", "html", "json", "textwrap"]
    exposed = {"pandas": pd, "numpy": np, "math": mathns}
    for name in PURE:
        exposed[name] = plain(importlib.import_module(name))

    DENIED = {"os", "sys", "subprocess", "socket", "ssl", "select", "selectors", "http", "urllib", "ftplib", "smtplib", "poplib", "imaplib",
    "telnetlib", "xmlrpc", "socketserver", "asyncio", "threading", "multiprocessing", "concurrent", "_thread", "shutil",
    "pathlib", "glob", "tempfile", "io", "builtins", "importlib", "ctypes", "pickle", "shelve", "marshal", "sqlite3",
    "dbm", "zipfile", "tarfile", "gzip", "bz2", "lzma", "inspect", "gc", "code", "codeop", "pdb", "runpy", "types",
    "signal", "resource", "pty", "fcntl", "termios", "webbrowser", "platform", "site", "sysconfig", "pkgutil",
    "zipimport", "logging", "ast", "dis", "trace", "tracemalloc", "atexit", "posix", "nt", "winreg", "msvcrt", "mmap",
    "fileinput", "linecache", "tokenize", "pydoc", "venv", "ensurepip", "distutils", "setuptools", "cgi", "cgitb",
    "wsgiref", "sched", "syslog", "pwd", "grp", "crypt", "readline", "curses", "tkinter", "turtle", "idlelib", "test",
    "unittest", "doctest", "timeit", "cProfile", "profile", "faulthandler", "weakref", "contextvars", "abc"}

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if isinstance(fromlist, list):
            # numpy / pandas import their own pieces lazily through C code, and that call passes a LIST (["__doc__"] or []).
            # An `import` statement in user code always passes None or a tuple, and `__import__` itself is not reachable.
            return _b.__import__(name, globals, locals, fromlist, level)
        if level:
            raise ImportError("blocked")
        if name not in exposed:
            if "." in name or name.startswith("_") or name in DENIED or name not in sys.stdlib_module_names:
                raise ImportError("blocked")
            exposed[name] = plain(importlib.import_module(name))
        return exposed[name]

    import builtins as _b
    DENY = {"open", "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars", "dir",
            "input", "breakpoint", "exit", "quit", "type", "super", "memoryview", "bytearray", "copyright", "credits", "license", "__build_class__", "__loader__",
            "__spec__", "__debug__", "SystemExit", "KeyboardInterrupt", "GeneratorExit", "BaseException"}
    safe = {n: getattr(_b, n) for n in dir(_b) if n not in DENY and not n.startswith("_")}
    safe["__import__"] = guarded_import

    def _type1(x):
        return _b.type(x)
    safe["type"] = _type1
    safe["__build_class__"] = _b.__build_class__     # `class` statements (the checker still refuses every __dunder__ name)
    safe["print"] = lambda *a, **k: None        # stdout carries the answer: a print() in the code must not corrupt it
    df = pickle.loads(open(tmpdir + "/df.pkl", "rb").read())
    src = open(tmpdir + "/code.py", encoding="utf-8").read()
    g = {"__builtins__": safe, "__name__": "govshield", "df": df.copy(), "pd": pd, "np": np, "math": mathns}
    try:
        extras = pickle.loads(open(tmpdir + "/extras.pkl", "rb").read())
    except OSError:
        extras = {}
    for k in ("df2", "df3", "df4", "df5", "df6", "df7", "df8"):
        if k in extras:
            g[k] = extras[k].copy()

    def visible_globals():
        """globals() for the model's code: a COPY holding only the names it can already use (df, df2.., pd, np, math and
        its own variables). No __builtins__, no underscore names, and changing the copy changes nothing."""
        return {k: v for k, v in g.items() if not str(k).startswith("_")}
    safe["globals"] = visible_globals
    try:
        exec(compile(src, "<agent>", "exec"), g)
    except BaseException as exc:                                   # the message may hold a value: drop it
        tb = traceback.extract_tb(exc.__traceback__)
        line = next((f.lineno for f in reversed(tb) if f.filename == "<agent>"), 0)
        print(json.dumps({"ok": False, "code": "RUNTIME_" + type(exc).__name__.upper()[:40], "line": int(line or 0)}))
        return
    res = g.get("result")
    pn = g.get("panels")
    style = _clean_style(g.get("style"))
    charts = []
    # a model sometimes puts the dashboard panels in `result` instead of `panels`
    if pn is None and isinstance(res, (list, tuple)) and res and all(
            isinstance(x, dict) and "chart" in x and "data" in x for x in res):
        pn, res = res, None

    def as_frame(obj):
        if isinstance(obj, pandas.Series):
            return obj.reset_index() if not isinstance(obj.index, pandas.RangeIndex) else obj.to_frame("value")
        if isinstance(obj, dict):
            return pandas.DataFrame({"key": [str(k) for k in obj], "value": list(obj.values())})
        if isinstance(obj, (list, tuple)):
            return pandas.DataFrame({"value": list(obj)})
        if isinstance(obj, (int, float, numpy.generic)):
            return pandas.DataFrame({"value": [obj]})
        return obj if isinstance(obj, pandas.DataFrame) else None

    def chart_of(kind, data, title="", icon=None, color=None):
        f = as_frame(data)
        if kind not in ("bar", "line", "pie", "kpi") or f is None or f.shape[1] < (1 if kind == "kpi" else 2) or not len(f):
            return None
        f = f.iloc[:24, :1 if kind == "kpi" else 2]
        cell = lambda v: None if (v is None or (isinstance(v, float) and v != v)) else str(v)
        one = {"chart": kind, "title": str(title)[:80], "columns": [str(x) for x in f.columns],
               "rows": [[cell(v) for v in r] for r in f.itertuples(index=False, name=None)]}
        ic = _icon_for(icon, title, style.get("icons") is True)
        if ic:
            one["icon"] = ic
        if isinstance(color, str) and _HEX.match(color.strip()):
            one["color"] = color.strip().lower()
        return one

    try:
        ch = g.get("chart")
        if isinstance(ch, str) and res is not None:
            one = chart_of(ch, res, "", None, None)
            if one:
                charts.append(one)
        if isinstance(pn, (list, tuple)):
            for item in list(pn)[:6]:
                if isinstance(item, dict):
                    one = chart_of(item.get("chart"), item.get("data"), item.get("title", ""), item.get("icon"), item.get("color"))
                    if one:
                        charts.append(one)
    except BaseException:
        charts = []
    if isinstance(res, pandas.Series):
        res = res.to_frame(name=str(res.name) if res.name is not None else "value").reset_index() \
            if res.index.name is not None or not isinstance(res.index, pandas.RangeIndex) else res.to_frame("value")
    elif res is None and (charts or isinstance(g.get("report"), str)):
        res = pandas.DataFrame()
    elif isinstance(res, (int, float, str, bool, numpy.generic)) or res is None:
        res = pandas.DataFrame({"value": [res]})
    elif isinstance(res, dict):
        res = pandas.DataFrame({"key": [str(k) for k in res], "value": list(res.values())})
    elif isinstance(res, (list, tuple)):
        if res and all(isinstance(x, dict) for x in res):
            res = pandas.DataFrame(list(res))                  # list of records -> real columns
        else:
            res = pandas.DataFrame({"value": list(res)})
    if not isinstance(res, pandas.DataFrame):
        print(json.dumps({"ok": False, "code": "BAD_RESULT_TYPE", "line": 0}))
        return
    truncated = len(res) > max_rows or len(res.columns) > max_cols
    res = res.iloc[:max_rows, :max_cols]
    rows = [[None if (v is None or (isinstance(v, float) and v != v)) else str(v) for v in r]
            for r in res.itertuples(index=False, name=None)]
    want = g.get("output")
    want = want.strip().lower() if isinstance(want, str) else ""
    title, report = g.get("title"), g.get("report")
    print(json.dumps({"ok": True, "columns": [str(c) for c in res.columns], "rows": rows,
                      "truncated": bool(truncated), "charts": charts,
                      "output": want[:8], "title": title[:120] if isinstance(title, str) else "", "style": style,
                      "report": report[:6000] if isinstance(report, str) else ""}, ensure_ascii=True))   # ASCII only: Windows stdout may be cp1252


main()
