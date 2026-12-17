"""Shared fixtures and paths for Phase 2 data engine tests."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples" / "engine_data"
