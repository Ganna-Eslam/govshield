"""The OCR vault belongs to a session: no module global, wiped when the session closes."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("local-service", "privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

import file_protect  # noqa: E402


def test_no_process_wide_vault():
    assert not hasattr(file_protect, "_IMAGE_VAULT")


def test_default_call_gets_a_private_vault():
    a, b = file_protect._vault(), file_protect._vault()
    assert a is not b


def test_session_vault_is_used_inside_the_call_and_reset_after():
    mine = file_protect.new_image_vault()
    seen = []
    orig = file_protect._protect_file_bytes
    file_protect._protect_file_bytes = lambda *a, **k: seen.append(file_protect._vault()) or {}
    try:
        file_protect.protect_file_bytes(b"x", vault=mine)
    finally:
        file_protect._protect_file_bytes = orig
    assert seen == [mine]
    assert file_protect._CURRENT_VAULT.get() is None


def test_close_wipes_values():
    v = file_protect.new_image_vault()
    tok = v.token_for("PHONE", "01012345678")
    assert v.mapping[tok] == "01012345678"
    v.close()
    assert not v.mapping and not v._by
