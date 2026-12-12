"""Vault: تخزين مؤقت مشفّر (AES-256-GCM) في الذاكرة فقط.

- نفس القيمة (بعد التوحيد) = نفس التوكن داخل نفس الـVault.
- التوكن عشوائي 48 بت مع فحص تصادم.
- كل عنصر له TTL، وclose() بيمسح كل حاجة.
- الأسرار (SECRET) مبتتخزنش أبداً: tokenize بترفض.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from canonical import canonical

TOKEN_RE = re.compile(r"\[\[[A-Z][A-Z_]*_[0-9A-F]{8,64}\]\]")
NEVER_STORE = frozenset({"SECRET"})
_TYPE_RE = re.compile(r"^[A-Z][A-Z_]*$")


class VaultClosed(RuntimeError):
    pass


@dataclass
class _Entry:
    nonce: bytes
    ciphertext: bytes
    expires: float
    key: bytes          # HMAC للقيمة الموحّدة (مش القيمة نفسها)


class Vault:
    def __init__(self, ttl_seconds: float = 900.0, token_bytes: int = 6, clock=time.monotonic):
        if token_bytes < 4:
            raise ValueError("token_bytes must be >= 4")
        self._ttl = float(ttl_seconds)
        self._nbytes = token_bytes
        self._clock = clock
        self._enc_key = bytearray(AESGCM.generate_key(256))
        self._hmac_key = bytearray(secrets.token_bytes(32))
        self._aes = AESGCM(bytes(self._enc_key))
        self._items: dict[str, _Entry] = {}
        self._by_key: dict[bytes, str] = {}
        self._lock = threading.RLock()
        self._closed = False

    # ---------- helpers ----------
    def _check_open(self):
        if self._closed:
            raise VaultClosed("vault is closed")

    def _purge_locked(self, now: float):
        for tok in [t for t, e in self._items.items() if e.expires <= now]:
            self._drop_locked(tok)

    def _drop_locked(self, tok: str):
        e = self._items.pop(tok, None)
        if e is not None and self._by_key.get(e.key) == tok:
            del self._by_key[e.key]

    # ---------- API ----------
    def tokenize(self, vtype: str, value: str) -> str:
        if vtype in NEVER_STORE:
            raise ValueError(f"{vtype} is never stored")
        if not _TYPE_RE.match(vtype):
            raise ValueError("bad type name")
        with self._lock:
            self._check_open()
            now = self._clock()
            self._purge_locked(now)
            k = hmac.digest(bytes(self._hmac_key),
                            f"{vtype}\x00{canonical(vtype, value)}".encode("utf-8"),
                            hashlib.sha256)
            existing = self._by_key.get(k)
            if existing:
                return existing
            while True:
                tok = f"[[{vtype}_{secrets.token_hex(self._nbytes).upper()}]]"
                if tok not in self._items:          # فحص التصادم
                    break
            nonce = secrets.token_bytes(12)
            ct = self._aes.encrypt(nonce, value.encode("utf-8"), tok.encode())  # AAD = التوكن
            self._items[tok] = _Entry(nonce, ct, now + self._ttl, k)
            self._by_key[k] = tok
            return tok

    def reveal(self, token: str):
        with self._lock:
            self._check_open()
            self._purge_locked(self._clock())
            e = self._items.get(token)
            if e is None:
                return None
            try:
                return self._aes.decrypt(e.nonce, e.ciphertext, token.encode()).decode("utf-8")
            except InvalidTag:
                return None

    def restore(self, text: str) -> str:
        return TOKEN_RE.sub(lambda m: self.reveal(m.group(0)) or m.group(0), text)

    def purge_expired(self) -> None:
        with self._lock:
            self._check_open()
            self._purge_locked(self._clock())

    def __len__(self):
        with self._lock:
            return 0 if self._closed else len(self._items)

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        with self._lock:
            self._items.clear()
            self._by_key.clear()
            for i in range(len(self._enc_key)):
                self._enc_key[i] = 0
            for i in range(len(self._hmac_key)):
                self._hmac_key[i] = 0
            self._aes = None
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
