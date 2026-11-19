"""Primitif keamanan generik: hash sandi dan token sesi login (C4).

Modul ini sengaja tidak bergantung pada FastAPI maupun tabel tertentu. Saat ini hanya
dipakai login admin. Tablet dan perangkat PVT tidak login: mereka memakai tautan/kode
bertoken acak yang hanya disimpan hash-nya (arsitektur §9, §18.3; dibuat di K1–K2).

Keputusan:
- **Argon2id** (`argon2-cffi`, parameter default pustaka) untuk hash sandi,
  sesuai arsitektur §8 ("Argon2/bcrypt"). Sandi tidak pernah disimpan plaintext.
- **Token sesi bertanda tangan** (`itsdangerous`, HMAC-SHA256 + timestamp, tanpa
  state di server).
  Token berisi `role`, `subject`, dan *fingerprint* kredensial. Mengganti sandi
  mengubah fingerprint sehingga semua sesi login lama otomatis tidak berlaku.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

MIN_SECRET_KEY_LENGTH = 32
MIN_PASSWORD_LENGTH = 8  # NIST SP 800-63B: minimal 8 karakter
MAX_PASSWORD_LENGTH = 1024  # batas atas agar input raksasa tidak membebani hashing

_TOKEN_SALT = "atc-session-v1"
_hasher = PasswordHasher()


class AuthConfigError(RuntimeError):
    """Konfigurasi autentikasi di server belum benar (mis. ATC_SECRET_KEY kosong)."""


# ---------------------------------------------------------------------------
# Sandi
# ---------------------------------------------------------------------------


def validate_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Sandi minimal {MIN_PASSWORD_LENGTH} karakter")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Sandi maksimal {MAX_PASSWORD_LENGTH} karakter")
    if password.strip() != password:
        raise ValueError("Sandi tidak boleh diawali atau diakhiri spasi")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hasher.hash("dummy-password-for-constant-time")


def burn_verify_time(password: str) -> None:
    """Jalankan verifikasi palsu agar waktu respons sama walau username salah."""
    verify_password(_dummy_hash(), password)


def credential_fingerprint(password_hash: str) -> str:
    """Sidik kredensial; berubah setiap kali sandi diganti."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Token sesi
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Principal:
    role: str  # saat ini hanya "admin"
    subject: str  # mis. username admin
    fingerprint: str


def require_secret_key(secret_key: str | None) -> str:
    if not secret_key or not secret_key.strip():
        raise AuthConfigError("ATC_SECRET_KEY belum diatur")
    if len(secret_key.strip()) < MIN_SECRET_KEY_LENGTH:
        raise AuthConfigError(f"ATC_SECRET_KEY minimal {MIN_SECRET_KEY_LENGTH} karakter")
    return secret_key.strip()


def _serializer(secret_key: str | None) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        require_secret_key(secret_key),
        salt=_TOKEN_SALT,
        signer_kwargs={"digest_method": hashlib.sha256},
    )


def issue_token(secret_key: str | None, principal: Principal) -> str:
    payload = {"r": principal.role, "s": principal.subject, "f": principal.fingerprint}
    return _serializer(secret_key).dumps(payload)


def read_token(secret_key: str | None, token: str | None, max_age_s: float) -> Principal | None:
    """Kembalikan Principal bila token sah dan belum kedaluwarsa; selain itu None."""
    if not token:
        return None
    try:
        data = _serializer(secret_key).loads(token, max_age=max_age_s)
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(data, dict):
        return None
    role, subject, fingerprint = data.get("r"), data.get("s"), data.get("f")
    if not all(isinstance(v, str) and v for v in (role, subject, fingerprint)):
        return None
    return Principal(role=role, subject=subject, fingerprint=fingerprint)
