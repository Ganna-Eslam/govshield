"""The packaged app runs transformers 4; the GLiNER model's tokenizer_config was saved by transformers 5."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine"))

import gliner_ner  # noqa: E402


def test_list_becomes_a_named_dict():
    out = gliner_ner._as_token_dict(["[PAD]", "[CLS]", "\u2581<extra_id_0>"])
    assert out == {"extra_special_token_0": "[PAD]", "extra_special_token_1": "[CLS]", "extra_special_token_2": "\u2581<extra_id_0>"}


def test_dict_and_empty_values_are_left_alone():
    d = {"a": "[X]"}
    assert gliner_ner._as_token_dict(d) is d
    assert gliner_ner._as_token_dict([]) == {}
    assert gliner_ner._as_token_dict(None) is None
