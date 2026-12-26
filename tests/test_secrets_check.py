"""منع أي سر تقني في أي خلية أو عنوان عمود (قاعدة الأسرار الموحدة)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine-data"))
import _paths  # noqa: F401,E402
from secrets_check import SecretInTable, scan_for_secrets  # noqa: E402

TABLE = {
    "الرقم القومي": ["29801011234567", "29905151234561", "30001011234569", "29512121234563"],
    "القسم": ["مبيعات", "حسابات", "مبيعات", "حسابات"],
    "الراتب": [5000, 6000, 7000, 8000],
}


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
        scan_for_secrets(t)
    assert secret not in str(e.value)


def test_secret_in_header_blocks():
    with pytest.raises(SecretInTable):
        scan_for_secrets({"password: abc12345": [1, 2]})


def test_clean_table_passes_scan():
    scan_for_secrets(TABLE)
