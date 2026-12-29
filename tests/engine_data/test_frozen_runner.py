"""In the packaged exe, advanced mode starts the child through the exe itself (no python on the PC)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

from govshield_data import code_runner


def test_frozen_build_uses_the_exe_flag(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"ok": True, "columns": ["value"], "rows": [["1"]]}).encode(), stderr=b"")

    monkeypatch.setattr(code_runner.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\GovShield\GovShield.exe")
    out = code_runner.run_code("result = 1", pd.DataFrame({"col_1": [1]}))
    assert out["ok"]
    assert seen["cmd"][:2] == [r"C:\GovShield\GovShield.exe", "--govshield-code-child"]
    assert "-I" not in seen["cmd"] and seen["cmd"][2].endswith("_code_child.py")


def test_normal_python_still_uses_isolated_mode(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=b'{"ok": true, "columns": [], "rows": []}', stderr=b"")

    monkeypatch.setattr(code_runner.subprocess, "run", fake_run)
    monkeypatch.delattr(sys, "frozen", raising=False)
    code_runner.run_code("result = 1", pd.DataFrame({"col_1": [1]}))
    assert seen["cmd"][1] == "-I"


def _launch():
    path = Path(__file__).resolve().parents[2] / "windows-pilot" / "launch.py"
    spec = importlib.util.spec_from_file_location("gs_launch", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_exe_child_refuses_any_other_script(tmp_path, monkeypatch):
    launch = _launch()
    exe_dir = tmp_path / "pkg"
    (exe_dir / "app" / "govshield_data").mkdir(parents=True)
    (exe_dir / "app" / "govshield_data" / "other.py").write_text("print(1)")
    (tmp_path / "_code_child.py").write_text("print(1)")                # right name, outside the app folder
    monkeypatch.setattr(sys, "executable", str(exe_dir / "GovShield.exe"))
    assert launch.CODE_CHILD_FLAG == code_runner.FROZEN_FLAG
    assert launch.run_code_child([str(exe_dir / "app" / "govshield_data" / "other.py"), "a", "1", "2"]) == 2
    assert launch.run_code_child([str(tmp_path / "_code_child.py"), "a", "1", "2"]) == 2
    assert launch.run_code_child(["x"]) == 2
