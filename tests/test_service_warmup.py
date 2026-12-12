import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "privacy-engine"))

import pipeline  # noqa: E402


def _load():
    spec = importlib.util.spec_from_file_location("gs_service_main", ROOT / "local-service" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_warm_up_runs_the_pipeline_and_leaves_no_session_behind():
    mod = _load()
    before = set(pipeline._SESSIONS)
    mod._warm_up()
    assert set(pipeline._SESSIONS) == before


def test_warm_up_failure_does_not_stop_the_service(monkeypatch):
    mod = _load()

    def boom(*a, **k):
        raise RuntimeError("models missing")

    monkeypatch.setattr(pipeline, "protect", boom)
    mod._warm_up()      # must not raise
