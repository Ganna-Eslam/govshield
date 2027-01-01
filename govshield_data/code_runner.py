"""Advanced mode, step 2: run checked code in a separate process on a temporary copy of the table.

What the child gets: `df`, `pd`, `np`, `math` and a short list of builtins. `import` only of an allow-list (cut-down copies), no files, no network
(sockets are replaced before the code runs), a hard time limit, an empty environment (so the LLM key is never
there) and a temp working directory that is deleted afterwards. What comes back: at most MAX_ROWS rows of
text values. Error details never leave the child: the caller only gets a code and a line number.
"""
from __future__ import annotations

import json
import os
import pickle
import subprocess
import sys
import tempfile
from pathlib import Path

from .code_check import check_code

MAX_ROWS = 1_000
MAX_COLS = 30
MAX_OUT_BYTES = 2_000_000
DEFAULT_TIMEOUT = 20

_RUNNER = Path(__file__).with_name("_code_child.py")
FROZEN_FLAG = "--govshield-code-child"


def _fail(code: str, line: int = 0, detail: str = "") -> dict:
    out = {"ok": False, "code": code, "line": line}
    if detail:
        out["detail"] = detail              # a word from the code (a name / module), never a value of the data
    return out


def run_code(src: str, df, extras: dict | None = None, *, timeout: int = DEFAULT_TIMEOUT,
             python: str | None = None) -> dict:
    """{"ok": True, "columns": [...], "rows": [[...]], "truncated": bool} or {"ok": False, "code": ..., "line": n}."""
    issues = check_code(src)
    if issues:
        return _fail(issues[0].code, issues[0].line, issues[0].detail)
    with tempfile.TemporaryDirectory(prefix="govshield-code-") as tmp:
        tmpdir = Path(tmp)
        (tmpdir / "df.pkl").write_bytes(pickle.dumps(df, protocol=4))
        if extras:
            (tmpdir / "extras.pkl").write_bytes(pickle.dumps(dict(extras), protocol=4))
        (tmpdir / "code.py").write_text(src, encoding="utf-8")
        env = {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP"):      # Windows needs these to start python
            if os.environ.get(k):
                env[k] = os.environ[k]
        if getattr(sys, "frozen", False):
            # Packaged exe: sys.executable is GovShield.exe, not python. The exe runs the child script when it is
            # started with this flag (see windows-pilot/launch.py); the child itself is the same checked script.
            cmd = [sys.executable, FROZEN_FLAG, str(_RUNNER), str(tmpdir), str(MAX_ROWS), str(MAX_COLS)]
        else:
            cmd = [python or sys.executable, "-I", str(_RUNNER), str(tmpdir), str(MAX_ROWS), str(MAX_COLS)]
        try:
            proc = subprocess.run(
                cmd,
                cwd=tmp, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return _fail("TIMEOUT")
        except OSError:
            return _fail("RUNNER_UNAVAILABLE")
        out = proc.stdout[:MAX_OUT_BYTES + 1]
        if len(out) > MAX_OUT_BYTES:
            return _fail("OUTPUT_TOO_LARGE")
        try:
            doc = json.loads(out.decode("utf-8"))
        except ValueError:
            return _fail("RUNNER_FAILED")
        if not isinstance(doc, dict) or doc.get("ok") is not True:
            code = doc.get("code") if isinstance(doc, dict) else None
            line = doc.get("line") if isinstance(doc, dict) else 0
            return _fail(code if isinstance(code, str) and code.isupper() else "RUNTIME_ERROR",
                         line if isinstance(line, int) else 0)
        return doc
