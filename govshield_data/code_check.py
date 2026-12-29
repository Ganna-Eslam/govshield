"""Advanced mode, step 1: decide whether a piece of model-written pandas code may run at all.

The code only ever sees a DataFrame called `df` (columns are the aliases col_1, col_2, ...) plus `pd`, `np`
and `math`. It must put its answer in a variable called `result`. This checker is a deny-by-default filter on
the syntax tree; the runner (code_runner.py) adds a second wall (restricted builtins, no network, time limit).
It protects against a model that hallucinates or is prompt-injected, not against a determined human attacker.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

MAX_CODE_CHARS = 8_000

ALLOWED_NODES = (
    ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Name, ast.Load, ast.Store, ast.Constant,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.keyword, ast.Attribute,
    ast.Subscript, ast.Slice, ast.Tuple, ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp,
    ast.GeneratorExp, ast.comprehension, ast.Lambda, ast.arguments, ast.arg, ast.For, ast.If, ast.Pass,
    ast.Break, ast.Continue, ast.Import, ast.ImportFrom, ast.alias, ast.JoinedStr, ast.FormattedValue, ast.Starred,
    ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.expr_context,
)

# `import x` is fine for these top-level modules only; the runner hands out cut-down copies of them
ALLOWED_IMPORTS = {"pandas", "numpy", "math", "statistics", "datetime", "re", "collections", "itertools",
                   "functools", "decimal", "fractions", "string", "difflib", "heapq", "bisect", "operator",
                   "random", "calendar", "unicodedata"}

# names the code may use besides its own variables (builtins are further restricted in the runner)
ALLOWED_GLOBALS = {"df", "pd", "np", "math", "result", "chart", "panels", "output", "title", "report", "style", "df2", "df3", "df4"}
FORBIDDEN_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars",
    "dir", "input", "breakpoint", "exit", "quit", "type", "object", "super", "memoryview", "bytearray", "help",
    "classmethod", "staticmethod", "property", "id",
}
FORBIDDEN_ATTRS = {
    "format", "format_map", "eval", "query", "plot", "style", "to_clipboard", "pipe", "read", "write",
    "system", "popen", "environ", "modules", "path", "os", "sys", "subprocess", "io", "compat", "testing", "util",
    "api", "core", "errors", "options", "set_option", "option_context",
}
ALLOWED_TO_ATTRS = {"to_numeric", "to_datetime", "to_timedelta", "to_dict", "to_list", "to_numpy", "to_frame",
                    "to_period", "to_timestamp", "to_series", "tolist"}


@dataclass(frozen=True)
class CodeIssue:
    code: str          # stable machine code, never contains data
    line: int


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
    assigned_result = False
    assigned_panels = False
    for node in ast.walk(tree):
        line = int(getattr(node, "lineno", 0) or 0)
        if not isinstance(node, ALLOWED_NODES):
            issues.append(CodeIssue("FORBIDDEN_SYNTAX_" + type(node).__name__.upper(), line))
            continue
        if isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES or (node.id.startswith("_") and node.id != "_"):
                issues.append(CodeIssue("FORBIDDEN_NAME", line))
            if isinstance(node.ctx, ast.Store) and node.id == "result":
                assigned_result = True
            if isinstance(node.ctx, ast.Store) and node.id in ("panels", "report"):
                assigned_panels = True
        elif isinstance(node, ast.Import):
            for al in node.names:
                if al.name not in ALLOWED_IMPORTS:                  # dotted names (pandas.io) are not in the list
                    issues.append(CodeIssue("FORBIDDEN_IMPORT", line))
                if al.asname and (al.asname.startswith("_") or al.asname in FORBIDDEN_NAMES):
                    issues.append(CodeIssue("FORBIDDEN_NAME", line))
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module not in ALLOWED_IMPORTS or any(al.name == "*" or al.name.startswith("_") for al in node.names):
                issues.append(CodeIssue("FORBIDDEN_IMPORT", line))
        elif isinstance(node, ast.Attribute):
            a = node.attr
            if a.startswith("_") or a in FORBIDDEN_ATTRS or a.startswith("read_"):
                issues.append(CodeIssue("FORBIDDEN_ATTRIBUTE", line))
            elif a.startswith("to_") and a not in ALLOWED_TO_ATTRS:
                issues.append(CodeIssue("FORBIDDEN_ATTRIBUTE", line))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) > 2_000:
            issues.append(CodeIssue("STRING_TOO_LONG", line))
    if not (assigned_result or assigned_panels):
        issues.append(CodeIssue("NO_RESULT", 0))
    return issues
