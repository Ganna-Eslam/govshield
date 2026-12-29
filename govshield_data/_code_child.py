# Runs inside the child process only. Never imported by the service.
import json
import math
import pickle
import sys
import traceback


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

    pd = ns(pandas, ["DataFrame", "Series", "concat", "merge", "to_numeric", "to_datetime", "to_timedelta", "cut",
                     "qcut", "pivot_table", "crosstab", "isna", "notna", "isnull", "notnull", "NaT", "Timestamp",
                     "Timedelta", "get_dummies", "melt", "unique", "factorize", "date_range", "NA", "Categorical",
                     "Grouper", "DateOffset", "Index", "MultiIndex", "wide_to_long", "isnull"])
    np = ns(numpy, ["array", "arange", "where", "select", "nan", "inf", "isnan", "isfinite", "sum", "mean", "median",
                    "std", "var", "min", "max", "abs", "sqrt", "log", "log10", "exp", "round", "floor", "ceil",
                    "percentile", "quantile", "cumsum", "cumprod", "diff", "clip", "sign", "maximum", "minimum",
                    "linspace", "unique", "argsort", "sort", "corrcoef", "polyfit", "polyval", "digitize", "histogram",
                    "isin", "nansum", "nanmean", "nanmedian", "nanstd", "nanmin", "nanmax", "float64", "int64", "zeros",
                    "ones", "power", "mod", "pi", "e"])
    mathns = ns(math, [n for n in dir(math) if not n.startswith("_")])

    import importlib
    import types

    def plain(mod):                      # a stdlib module without its sub-modules (so no way to reach os/sys)
        o = ns(mod, [n for n in dir(mod) if not n.startswith("_") and not isinstance(getattr(mod, n), types.ModuleType)])
        return o

    PURE = ["statistics", "datetime", "re", "collections", "itertools", "functools", "decimal", "fractions", "string",
            "difflib", "heapq", "bisect", "operator", "random", "calendar", "unicodedata"]
    exposed = {"pandas": pd, "numpy": np, "math": mathns}
    for name in PURE:
        exposed[name] = plain(importlib.import_module(name))

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level or name not in exposed:
            raise ImportError("blocked")
        return exposed[name]

    safe = {n: __builtins__[n] if isinstance(__builtins__, dict) else getattr(__builtins__, n)
            for n in ("len", "range", "min", "max", "sum", "abs", "round", "sorted", "enumerate", "zip", "list", "dict",
                      "set", "tuple", "str", "int", "float", "bool", "any", "all", "map", "filter", "reversed",
                      "isinstance", "divmod", "pow", "slice", "True", "False", "None", "ValueError", "KeyError",
                      "ZeroDivisionError", "Exception")}
    safe["__import__"] = guarded_import
    df = pickle.loads(open(tmpdir + "/df.pkl", "rb").read())
    src = open(tmpdir + "/code.py", encoding="utf-8").read()
    g = {"__builtins__": safe, "df": df.copy(), "pd": pd, "np": np, "math": mathns}
    try:
        exec(compile(src, "<agent>", "exec"), g)
    except BaseException as exc:                                   # the message may hold a value: drop it
        tb = traceback.extract_tb(exc.__traceback__)
        line = next((f.lineno for f in reversed(tb) if f.filename == "<agent>"), 0)
        print(json.dumps({"ok": False, "code": "RUNTIME_" + type(exc).__name__.upper()[:40], "line": int(line or 0)}))
        return
    res = g.get("result")
    charts = []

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

    def chart_of(kind, data, title=""):
        f = as_frame(data)
        if kind not in ("bar", "line", "pie", "kpi") or f is None or f.shape[1] < (1 if kind == "kpi" else 2) or not len(f):
            return None
        f = f.iloc[:24, :1 if kind == "kpi" else 2]
        cell = lambda v: None if (v is None or (isinstance(v, float) and v != v)) else str(v)
        return {"chart": kind, "title": str(title)[:80], "columns": [str(x) for x in f.columns],
                "rows": [[cell(v) for v in r] for r in f.itertuples(index=False, name=None)]}

    try:
        ch = g.get("chart")
        if isinstance(ch, str) and res is not None:
            one = chart_of(ch, res)
            if one:
                charts.append(one)
        pn = g.get("panels")
        if isinstance(pn, (list, tuple)):
            for item in list(pn)[:6]:
                if isinstance(item, dict):
                    one = chart_of(item.get("chart"), item.get("data"), item.get("title", ""))
                    if one:
                        charts.append(one)
    except BaseException:
        charts = []
    if isinstance(res, pandas.Series):
        res = res.to_frame(name=str(res.name) if res.name is not None else "value").reset_index() \
            if res.index.name is not None or not isinstance(res.index, pandas.RangeIndex) else res.to_frame("value")
    elif res is None and charts:
        res = pandas.DataFrame()
    elif isinstance(res, (int, float, str, bool, numpy.generic)) or res is None:
        res = pandas.DataFrame({"value": [res]})
    elif isinstance(res, dict):
        res = pandas.DataFrame({"key": [str(k) for k in res], "value": list(res.values())})
    elif isinstance(res, (list, tuple)):
        res = pandas.DataFrame({"value": list(res)})
    if not isinstance(res, pandas.DataFrame):
        print(json.dumps({"ok": False, "code": "BAD_RESULT_TYPE", "line": 0}))
        return
    truncated = len(res) > max_rows or len(res.columns) > max_cols
    res = res.iloc[:max_rows, :max_cols]
    rows = [[None if (v is None or (isinstance(v, float) and v != v)) else str(v) for v in r]
            for r in res.itertuples(index=False, name=None)]
    print(json.dumps({"ok": True, "columns": [str(c) for c in res.columns], "rows": rows,
                      "truncated": bool(truncated), "charts": charts}, ensure_ascii=True))   # ASCII only: Windows stdout may be cp1252


main()
