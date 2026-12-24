"""Phase 2 / أسبوع 1: Aliases + منع أي سر تقني في أي خلية."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine-data"))
import _paths  # noqa: F401,E402
from aliases import SecretInTable, build_aliases, scan_for_secrets  # noqa: E402
from column_classifier import classify_table  # noqa: E402

TABLE = {
    "الرقم القومي": ["29801011234567", "29905151234561", "30001011234569", "29512121234563"],
    "القسم": ["مبيعات", "حسابات", "مبيعات", "حسابات"],
    "الراتب": [5000, 6000, 7000, 8000],
}


def test_schema_has_no_real_names_or_values():
    infos = classify_table(TABLE)
    am = build_aliases(TABLE, infos)
    dump = json.dumps(am.schema(), ensure_ascii=False)
    for real in ["الرقم القومي", "القسم", "الراتب", "مبيعات", "حسابات", "29801011234567"]:
        assert real not in dump
    assert [c["alias"] for c in am.schema()] == ["c1", "c2", "c3"]


def test_categorical_values_get_aliases_and_map_back():
    am = build_aliases(TABLE, classify_table(TABLE))
    assert "values" in am.schema()[1]
    va = am.value_alias["c2"]["مبيعات"]
    assert am.real_value("c2", va) == "مبيعات"


def test_identifier_and_measure_values_never_aliased():
    am = build_aliases(TABLE, classify_table(TABLE))
    assert "c1" not in am.value_alias and "c3" not in am.value_alias


@pytest.mark.parametrize("secret", [
    "AKIAABCDEFGHIJKLMNOP",
    "password: Sup3rS3cret!",
    "postgres://admin:hunter2@db.internal:5432/app",
    "-----BEGIN RSA PRIVATE KEY-----",
    "sk-abcdefghijklmnopqrstuvwxyz123456",
])
def test_secret_in_any_cell_blocks_whole_file(secret):
    t = {"a": ["x", "y", "z"], "notes": ["ok", secret, "fine"]}
    with pytest.raises(SecretInTable) as e:
        build_aliases(t, classify_table(t))
    assert secret not in str(e.value)


def test_secret_in_header_blocks():
    with pytest.raises(SecretInTable):
        scan_for_secrets({"password: abc12345": [1, 2]})


def test_clean_table_passes_scan():
    scan_for_secrets(TABLE)
