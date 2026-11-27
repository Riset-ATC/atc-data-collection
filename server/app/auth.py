"""Lapisan autentikasi FastAPI: cookie sesi, dependency `require_admin`, rate limit login.

Cookie:
- nama cookie `atc_<role>` (saat ini hanya `atc_admin`; tablet tidak login, arsitektur §9);
- `HttpOnly` (tidak terbaca JavaScript), `SameSite=Lax` (tidak terkirim pada POST
  lintas situs), `Secure` di luar mode development (produksi lewat HTTPS Caddy);
- token tanpa state di server: logout menghapus cookie di browser. Untuk mencabut
  semua sesi (mis. sandi bocor), ganti sandi lewat CLI.
"""

from __future__ import annotations

import time
from collections import deque
from threading import Lock

from fastapi import HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.models import AdminAccount
from app.security import (
    AuthConfigError,
    Principal,
    credential_fingerprint,
    issue_token,
    read_token,
    require_secret_key,
)
from app.services.admin_account import get_admin_account

ADMIN_ROLE = "admin"


def cookie_name(role: str) -> str:
    return f"atc_{role}"


def max_age_seconds(settings: Settings) -> int:
    return int(settings.session_hours * 3600)


def set_session_cookie(response: Response, settings: Settings, principal: Principal) -> None:
    token = issue_token(settings.secret_key, principal)
    response.set_cookie(
        cookie_name(principal.role),
        token,
        max_age=max_age_seconds(settings),
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def clear_session_cookie(response: Response, settings: Settings, role: str) -> None:
    response.delete_cookie(
        cookie_name(role),
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def ensure_auth_configured(settings: Settings) -> None:
    try:
        require_secret_key(settings.secret_key)
    except AuthConfigError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


def admin_principal(account: AdminAccount) -> Principal:
    return Principal(
        role=ADMIN_ROLE,
        subject=account.username,
        fingerprint=credential_fingerprint(account.password_hash),
    )


_UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    detail="Belum login atau sesi login sudah berakhir",
)


def require_admin(request: Request) -> AdminAccount:
    """Dependency untuk semua endpoint admin.

    Akun dibaca dengan sesi database PENDEK yang ditutup sebelum endpoint berjalan (uji 27/11).
    Dulu dependency ini memakai `get_db`, yang menahan satu koneksi sampai respons selesai; endpoint
    yang membuka sesi sendiri lalu butuh koneksi KEDUA. Saat ±15 request dashboard datang bersamaan,
    semua memegang koneksi pertama dan menunggu koneksi kedua: pool (5+10) habis dan API macet.
    """
    settings = get_settings()
    ensure_auth_configured(settings)
    principal = read_token(
        settings.secret_key,
        request.cookies.get(cookie_name(ADMIN_ROLE)),
        max_age_seconds(settings),
    )
    if principal is None or principal.role != ADMIN_ROLE:
        raise _UNAUTHORIZED
    with Session(get_engine()) as db:
        account = get_admin_account(db)
        if account is not None:
            db.expunge(account)  # kolom sudah dimuat; objek tetap bisa dibaca setelah sesi ditutup
    # Akun dihapus, username diganti, atau sandi diganti -> token lama tidak berlaku.
    if account is None or admin_principal(account) != principal:
        raise _UNAUTHORIZED
    return account


class LoginRateLimiter:
    """Batasi percobaan login gagal per IP (in-memory; cukup untuk 1 worker Uvicorn).

    IP diambil dari `request.client`. Di balik Caddy, Uvicorn mengisi nilai ini dari
    `X-Forwarded-For` hanya untuk proxy tepercaya (`--forwarded-allow-ips`, default
    127.0.0.1), sehingga header palsu dari klien tidak bisa dipakai untuk mengelak.
    """

    def __init__(self, max_failures: int = 10, window_s: float = 15 * 60) -> None:
        self.max_failures = max_failures
        self.window_s = window_s
        self._failures: dict[str, deque[float]] = {}
        self._lock = Lock()

    def _prune(self, key: str, now: float) -> deque[float] | None:
        """Buang kegagalan yang sudah di luar jendela waktu.

        Entri kosong dihapus agar memori tidak terus bertambah oleh IP yang hanya
        mengecek status (mis. login berhasil) atau yang kegagalannya sudah kedaluwarsa.
        """
        q = self._failures.get(key)
        if q is None:
            return None
        while q and now - q[0] > self.window_s:
            q.popleft()
        if not q:
            del self._failures[key]
            return None
        return q

    def is_blocked(self, key: str) -> bool:
        with self._lock:
            q = self._prune(key, time.monotonic())
            return q is not None and len(q) >= self.max_failures

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            q = self._prune(key, now)
            if q is None:
                q = self._failures[key] = deque()
            q.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------------------
# Token live view (WHEP) — C6, arsitektur §6
# ---------------------------------------------------------------------------

LIVE_ROLE = "live"
# Token hanya dipakai saat membuka sesi WHEP; sesi yang sudah berjalan tidak diputus
# ketika token kedaluwarsa. Web admin mengambil token baru setiap kali menyambung.
LIVE_TOKEN_TTL_S = 120


def issue_live_token(settings: Settings, account: AdminAccount) -> str:
    principal = Principal(
        role=LIVE_ROLE,
        subject=account.username,
        fingerprint=credential_fingerprint(account.password_hash),
    )
    return issue_token(settings.secret_key, principal)


def live_token_valid(db: Session, settings: Settings, token: str | None) -> bool:
    """Token sah, belum kedaluwarsa, dan diterbitkan untuk kredensial admin yang berlaku."""
    try:
        principal = read_token(settings.secret_key, token, LIVE_TOKEN_TTL_S)
    except AuthConfigError:
        return False
    if principal is None or principal.role != LIVE_ROLE:
        return False
    account = get_admin_account(db)
    if account is None:
        return False
    return principal.subject == account.username and principal.fingerprint == credential_fingerprint(
        account.password_hash
    )
