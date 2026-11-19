"""Akun admin bersama (keputusan §1): satu baris `admin_account` (id = 1)."""

from __future__ import annotations

import re
import secrets

from sqlalchemy.orm import Session

from app.models import AdminAccount
from app.security import (
    burn_verify_time,
    hash_password,
    password_needs_rehash,
    validate_new_password,
    verify_password,
)

ADMIN_ID = 1
DEFAULT_USERNAME = "admin"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")


def validate_username(username: str) -> str:
    username = username.strip()
    if not USERNAME_RE.fullmatch(username):
        raise ValueError("Username 3–64 karakter: huruf, angka, titik, garis bawah, atau tanda hubung")
    return username


def get_admin_account(db: Session) -> AdminAccount | None:
    return db.get(AdminAccount, ADMIN_ID)


def set_admin_password(db: Session, password: str, username: str | None = None) -> AdminAccount:
    """Buat atau perbarui akun admin. Username lama dipakai bila tidak diberikan."""
    validate_new_password(password)
    account = get_admin_account(db)
    if account is None:
        account = AdminAccount(
            id=ADMIN_ID,
            username=validate_username(username or DEFAULT_USERNAME),
            password_hash=hash_password(password),
        )
        db.add(account)
    else:
        if username is not None:
            account.username = validate_username(username)
        account.password_hash = hash_password(password)
    db.commit()
    return account


def authenticate_admin(db: Session, username: str, password: str) -> AdminAccount | None:
    """Kembalikan akun bila username & sandi cocok; None bila tidak."""
    account = get_admin_account(db)
    if account is None:
        burn_verify_time(password)
        return None
    username_ok = secrets.compare_digest(
        account.username.encode("utf-8"), username.strip().encode("utf-8")
    )
    # Sandi selalu diverifikasi (juga saat username salah) agar waktu respons sama.
    password_ok = verify_password(account.password_hash, password)
    if not (username_ok and password_ok):
        return None
    if password_needs_rehash(account.password_hash):
        account.password_hash = hash_password(password)
        db.commit()
    return account
