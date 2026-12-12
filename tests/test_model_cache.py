"""Model pinning tests. Run: python tests/test_model_pinning.py
The cache test needs the pinned models to be downloaded (py tools/download_models.py)."""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "detection"))

import ner  # noqa: E402
from huggingface_hub import try_to_load_from_cache  # noqa: E402


def test_only_full_sha_accepted():
    for bad in ["main", "refs/pr/1", "v1.0", "36e7d767", "36E7D767D339B7ED97E8861245DB2AEF8CB4AA03", "", None]:
        try:
            ner.check_revision(bad)
        except ValueError:
            continue
        raise AssertionError(f"revision {bad!r} was accepted")
    ner.check_revision("36e7d767d339b7ed97e8861245db2aef8cb4aa03")
    print("only full sha accepted OK")


def test_unpinned_model_refused():
    try:
        ner.resolve_revision("some-org/some-other-model")
    except ValueError:
        print("unpinned model refused OK")
        return
    raise AssertionError("an unpinned model was accepted")


def test_pins_are_valid_shas():
    for repo, spec in ner.PINNED.items():
        ner.check_revision(spec["revision"])
    print("pins are full shas OK")


def test_offline_by_default():
    assert os.environ.get("HF_HUB_OFFLINE") == "1", "HF_HUB_OFFLINE is not 1: the app could fetch from the Hub"
    print("offline by default OK")


def test_pinned_models_are_cached():
    for repo, spec in ner.PINNED.items():
        for fname in ("config.json", spec["weights"]):
            p = try_to_load_from_cache(repo, fname, revision=spec["revision"])
            assert isinstance(p, str), (f"{repo} @ {spec['revision'][:8]}: {fname} is not in the local cache "
                                        "(run: py tools\\download_models.py)")
    print("pinned models are in the local cache OK")


if __name__ == "__main__":
    test_only_full_sha_accepted()
    test_unpinned_model_refused()
    test_pins_are_valid_shas()
    test_offline_by_default()
    test_pinned_models_are_cached()
    print("PASSED")
