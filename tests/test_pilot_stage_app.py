"""The installer's app folder must carry every module of the local service (it once missed new ones)."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_stage_app_copies_every_service_module(tmp_path):
    spec = importlib.util.spec_from_file_location("govshield_prepare", ROOT / "windows-pilot" / "prepare.py")
    prepare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prepare)
    prepare.stage_app(tmp_path)
    staged = {p.name for p in (tmp_path / "app" / "local-service").glob("*.py")}
    source = {p.name for p in (ROOT / "local-service").glob("*.py")}
    assert source <= staged, sorted(source - staged)
    assert {"main.py", "chat_code.py", "local_calc.py"} <= staged
