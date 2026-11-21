"""Endpoint internal untuk MediaMTX: autentikasi HTTP dan hook (C6; arsitektur §6, §17.6).

Hanya untuk proses di server yang sama:
- path `/internal/...` tidak di-proxy Caddy maupun Vite (keduanya hanya `/api` dan `/live`);
- setiap request wajib berasal dari loopback dan tidak membawa header proxy
  (`X-Forwarded-For`/`Forwarded`), sehingga request yang lewat Caddy ditolak walau
  Caddy sendiri berjalan di 127.0.0.1.
"""

from __future__ import annotations

import logging
import re
from ipaddress import ip_address

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import live_token_valid
from app.config import get_settings
from app.db import get_db
from app.services import hooks
from app.services.hooks import HookInvalid

logger = logging.getLogger(__name__)

_PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip")


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def require_local(request: Request) -> None:
    host = request.client.host if request.client else None
    if not _is_loopback(host) or any(h in request.headers for h in _PROXY_HEADERS):
        logger.warning("Akses endpoint internal ditolak dari %s (%s)", host, request.url.path)
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Endpoint internal hanya untuk proses lokal")


router = APIRouter(prefix="/internal/mediamtx", tags=["internal"], dependencies=[Depends(require_local)])


# ---- Autentikasi HTTP MediaMTX ------------------------------------------------


class MediaMTXAuthRequest(BaseModel):
    """Payload `authMethod: http` MediaMTX (mediamtx.org, Authentication)."""

    user: str | None = None
    password: str | None = None
    token: str | None = None
    ip: str | None = None
    action: str
    path: str | None = None
    protocol: str | None = None
    id: str | None = None
    query: str | None = None


def authorize(db: Session, payload: MediaMTXAuthRequest) -> tuple[bool, str]:
    """Aturan akses MediaMTX (§6). Kembalikan (diizinkan, alasan)."""
    settings = get_settings()
    stations = set(settings.stations)
    from_loopback = _is_loopback(payload.ip)
    if payload.path not in stations:
        return False, f"path {payload.path!r} bukan meja"
    if payload.action == "publish":
        # Hanya FFmpeg lokal (runOnInit) yang boleh mengirim stream kamera.
        return (True, "publish lokal") if from_loopback else (False, "publish hanya dari localhost")
    if payload.action == "read":
        if payload.protocol == "webrtc":
            # Live view admin lewat WHEP: wajib token berumur pendek dari /api/admin/live-token.
            if live_token_valid(db, settings, payload.token):
                return True, "token live view sah"
            return False, "token live view tidak sah atau kedaluwarsa"
        if payload.protocol == "rtsp" and from_loopback:
            # Alat pemeriksa lokal (mis. ffprobe) di server.
            return True, "baca RTSP lokal"
        return False, f"read lewat {payload.protocol} tidak diizinkan"
    return False, f"aksi {payload.action!r} tidak diizinkan"


@router.post("/auth")
def mediamtx_auth(payload: MediaMTXAuthRequest, db: Session = Depends(get_db)) -> Response:
    allowed, reason = authorize(db, payload)
    if not allowed:
        logger.info(
            "MediaMTX auth ditolak: action=%s path=%s protocol=%s ip=%s (%s)",
            payload.action, payload.path, payload.protocol, payload.ip, reason,
        )
        return Response(status_code=status.HTTP_401_UNAUTHORIZED)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Hook ---------------------------------------------------------------------


def _run(fn, *args) -> Response:  # noqa: ANN001
    try:
        fn(*args)
    except HookInvalid as exc:
        logger.error("Hook MediaMTX tidak sah: %s", exc)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/hooks/available")
def hook_available(path: str = Query(...), db: Session = Depends(get_db)) -> Response:
    return _run(hooks.handle_stream_state, db, get_settings(), path, True)


@router.post("/hooks/unavailable")
def hook_unavailable(path: str = Query(...), db: Session = Depends(get_db)) -> Response:
    return _run(hooks.handle_stream_state, db, get_settings(), path, False)


@router.post("/hooks/segment-create")
def hook_segment_create(
    path: str = Query(...), segment: str = Query(..., min_length=1), db: Session = Depends(get_db)
) -> Response:
    return _run(hooks.handle_segment_create, db, get_settings(), path, segment)


@router.post("/hooks/segment-complete")
def hook_segment_complete(
    path: str = Query(...),
    segment: str = Query(..., min_length=1),
    duration: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    return _run(hooks.handle_segment_complete, db, get_settings(), path, segment, duration)


# ---- Izin sertifikat on-demand Caddy (C9) --------------------------------------
# Caddy menerbitkan sertifikat `tls internal` untuk IP/nama apa pun yang dipakai mengakses server
# (IP nuc-riset berbeda di tiap WiFi). Sebelum menerbitkan, Caddy bertanya ke sini (loopback).
# CA-nya lokal (bukan CA publik), jadi cukup dipastikan nama itu IP atau hostname yang wajar.

caddy_router = APIRouter(prefix="/internal/caddy", tags=["internal"], dependencies=[Depends(require_local)])

_HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


@caddy_router.get("/ask")
def caddy_ask(domain: str = Query(..., max_length=253)) -> Response:
    try:
        ip_address(domain)
        allowed = True
    except ValueError:
        allowed = _HOSTNAME.fullmatch(domain) is not None
    return Response(status_code=200 if allowed else 403)
