import sys, pathlib, itertools
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
for sub in ("detection", "vault"):
    sys.path.insert(0, str(ROOT / sub))

import session_vault
from session_vault import Vault, VaultClosed

NID = "29801011234567"


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t


def test_same_value_same_token_and_roundtrip():
    v = Vault()
    t1, t2 = v.tokenize("NID", NID), v.tokenize("NID", NID)
    assert t1 == t2 and len(v) == 1
    assert v.reveal(t1) == NID
    assert v.restore(f"الرقم {t1} تمام") == f"الرقم {NID} تمام"


def test_different_values_and_types_get_different_tokens():
    v = Vault()
    assert v.tokenize("NID", NID) != v.tokenize("NID", "29801011234568")
    assert v.tokenize("PHONE", "01012345678") != v.tokenize("LANDLINE", "01012345678")


def test_equivalent_writings_share_token():
    v = Vault()
    base = v.tokenize("NID", NID)
    assert v.tokenize("NID", "\u200b".join(NID)) == base          # حروف خفية
    assert v.tokenize("NID", "٢٩٨٠١٠١١٢٣٤٥٦٧") == base             # أرقام عربية
    assert v.tokenize("NID", "2980 1011 2345 67") == base         # مسافات


def test_token_is_long_and_formatted():
    tok = Vault().tokenize("EMAIL", "a@b.com")
    assert tok.startswith("[[EMAIL_") and tok.endswith("]]")
    assert len(tok.split("_")[-1].rstrip("]")) >= 12


def test_collision_check(monkeypatch):
    seq = itertools.chain(["AAAAAAAAAAAA", "AAAAAAAAAAAA", "BBBBBBBBBBBB"])
    monkeypatch.setattr(session_vault.secrets, "token_hex", lambda n: next(seq))
    v = Vault()
    a = v.tokenize("PERSON", "احمد")
    b = v.tokenize("PERSON", "محمد")
    assert a != b and len(v) == 2


def test_ttl_expiry():
    clk = Clock()
    v = Vault(ttl_seconds=10, clock=clk)
    tok = v.tokenize("NID", NID)
    clk.t = 9
    assert v.reveal(tok) == NID
    clk.t = 11
    assert v.reveal(tok) is None
    assert len(v) == 0
    assert v.restore(f"x {tok}") == f"x {tok}"       # التوكن المنتهي يفضل زي ما هو
    assert v.tokenize("NID", NID) != tok              # توكن جديد بعد الانتهاء


def test_close_wipes_everything():
    v = Vault()
    tok = v.tokenize("NID", NID)
    v.close()
    assert v.closed and len(v) == 0
    assert not any(v._enc_key) and not any(v._hmac_key)
    with pytest.raises(VaultClosed):
        v.tokenize("NID", NID)
    with pytest.raises(VaultClosed):
        v.reveal(tok)


def test_context_manager_closes():
    with Vault() as v:
        v.tokenize("NID", NID)
    assert v.closed


def test_secret_never_stored():
    v = Vault()
    with pytest.raises(ValueError):
        v.tokenize("SECRET", "sk-abcdefghijklmnopqrstuvwxyz")
    assert len(v) == 0


def test_plaintext_not_in_memory_structures():
    v = Vault()
    v.tokenize("NID", NID)
    blob = b"".join(e.nonce + e.ciphertext + e.key for e in v._items.values())
    assert NID.encode() not in blob


def test_ciphertext_bound_to_token():
    v = Vault()
    a = v.tokenize("NID", NID)
    b = v.tokenize("NID", "29801011234568")
    v._items[a], v._items[b] = v._items[b], v._items[a]            # تبديل خبيث
    assert v.reveal(a) is None and v.reveal(b) is None
