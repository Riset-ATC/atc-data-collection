"""Login/logout akun admin bersama (C4, arsitektur §17.6)."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import (
    ADMIN_ROLE,
    admin_principal,
    clear_session_cookie,
    client_key,
    ensure_auth_configured,
    require_admin,
    set_session_cookie,
)
from app.config import get_settings
from app.db import get_db
from app.models import AdminAccount
from app.security import MAX_PASSWORD_LENGTH
from app.services.admin_account import authenticate_admin, get_admin_account

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class Me(BaseModel):
    username: str
    role: str


@router.post("/login", response_model=Me)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    ensure_auth_configured(settings)

    limiter = request.app.state.login_limiter
    key = client_key(request)
    if limiter.is_blocked(key):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Terlalu banyak percobaan login gagal. Coba lagi beberapa menit lagi.",
        )

    if get_admin_account(db) is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Akun admin belum dibuat. Jalankan: python -m app.cli set-admin-password",
        )

    account = authenticate_admin(db, payload.username, payload.password)
    if account is None:
        limiter.record_failure(key)
        # Pesan sama untuk username atau sandi salah.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Username atau sandi salah")

    limiter.reset(key)
    set_session_cookie(response, settings, admin_principal(account))
    return Me(username=account.username, role=ADMIN_ROLE)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    clear_session_cookie(response, get_settings(), ADMIN_ROLE)


@router.get("/me", response_model=Me)
def me(account: AdminAccount = Depends(require_admin)):
    return Me(username=account.username, role=ADMIN_ROLE)
