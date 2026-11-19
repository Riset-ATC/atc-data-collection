"""Login admin, perlindungan route admin, dan CLI (kriteria review C4)."""

from __future__ import annotations

import io
import time

import pytest
from alembic import command
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from sqlalchemy.orm import Session

from app import cli
from app.auth import LoginRateLimiter
from app.config import get_settings
from app.db import get_engine
from app.main import create_app
from app.models import AdminAccount
from app.security import (
    Principal,
    credential_fingerprint,
    hash_password,
    issue_token,
    read_token,
    verify_password,
)
from tests.conftest import alembic_config

SECRET = "s" * 48
PASSWORD = "sandi-rahasia-123"


@pytest.fixture
def app_db(monkeypatch):
    """Database aplikasi (sesuai settings) yang sudah dimigrasikan + secret key."""
    monkeypatch.setenv("ATC_SECRET_KEY", SECRET)
    get_settings.cache_clear()
    command.upgrade(alembic_config(get_settings().resolved_db_path), "head")


@pytest.fixture
def client(app_db) -> TestClient:
    return TestClient(create_app())


def run_cli(monkeypatch, argv: list[str], stdin: str = "") -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    return cli.main(argv)


@pytest.fixture
def admin(app_db, monkeypatch) -> None:
    assert run_cli(monkeypatch, ["set-admin-password", "--password-stdin"], PASSWORD + "\n") == 0


def login(client: TestClient, username: str = "admin", password: str = PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def admin_row() -> AdminAccount:
    with Session(get_engine()) as db:
        return db.get(AdminAccount, 1)


# --- CLI -------------------------------------------------------------------


def test_cli_creates_admin_with_argon2_hash(admin):
    row = admin_row()
    assert row.username == "admin"
    assert row.password_hash.startswith("$argon2id$")
    assert PASSWORD not in row.password_hash
    assert verify_password(row.password_hash, PASSWORD)


def test_cli_rejects_short_password(app_db, monkeypatch, capsys):
    assert run_cli(monkeypatch, ["set-admin-password", "--password-stdin"], "pendek\n") == cli.EXIT_INVALID
    assert "minimal" in capsys.readouterr().err
    assert admin_row() is None


def test_cli_interactive_requires_matching_confirmation(app_db, monkeypatch):
    answers = iter([PASSWORD, PASSWORD + "x"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    assert cli.main(["set-admin-password"]) == cli.EXIT_INVALID
    assert admin_row() is None


def test_cli_can_change_username(admin, monkeypatch):
    assert run_cli(monkeypatch, ["set-admin-password", "--username", "tim_riset", "--password-stdin"], PASSWORD + "\n") == 0
    assert admin_row().username == "tim_riset"


def test_cli_refuses_unmigrated_database(monkeypatch, capsys):
    assert run_cli(monkeypatch, ["set-admin-password", "--password-stdin"], PASSWORD + "\n") == cli.EXIT_NOT_READY
    assert "alembic upgrade head" in capsys.readouterr().err


# --- Login -----------------------------------------------------------------


def test_login_success_sets_hardened_cookie(client, admin):
    r = login(client)
    assert r.status_code == 200
    assert r.json() == {"username": "admin", "role": "admin"}
    set_cookie = r.headers["set-cookie"]
    assert set_cookie.startswith("atc_admin=")
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Path=/" in set_cookie
    assert "Secure" not in set_cookie  # mode development (http lokal)
    assert client.get("/api/auth/me").json() == {"username": "admin", "role": "admin"}


def test_cookie_is_secure_outside_development(app_db, admin, monkeypatch):
    monkeypatch.setenv("ATC_ENVIRONMENT", "production")
    get_settings.cache_clear()
    r = login(TestClient(create_app()))
    assert r.status_code == 200
    assert "Secure" in r.headers["set-cookie"]


@pytest.mark.parametrize(
    ("username", "password"),
    [("admin", "sandi-salah-123"), ("bukan_admin", PASSWORD), ("ADMIN", PASSWORD)],
)
def test_wrong_credentials_rejected_with_same_message(client, admin, username, password):
    r = login(client, username, password)
    assert r.status_code == 401
    assert r.json()["detail"] == "Username atau sandi salah"
    assert "set-cookie" not in r.headers
    assert client.get("/api/auth/me").status_code == 401


def test_login_without_admin_account(client):
    r = login(client)
    assert r.status_code == 503
    assert "set-admin-password" in r.json()["detail"]


@pytest.mark.parametrize("secret", ["", "terlalu-pendek"])
def test_login_requires_configured_secret_key(app_db, admin, monkeypatch, secret):
    monkeypatch.setenv("ATC_SECRET_KEY", secret)
    get_settings.cache_clear()
    r = login(TestClient(create_app()))
    assert r.status_code == 503
    assert "ATC_SECRET_KEY" in r.json()["detail"]


def test_login_on_unmigrated_database_returns_503(monkeypatch):
    monkeypatch.setenv("ATC_SECRET_KEY", SECRET)
    get_settings.cache_clear()
    r = login(TestClient(create_app()))
    assert r.status_code == 503
    assert "alembic upgrade head" in r.json()["detail"]


def test_rate_limit_blocks_after_repeated_failures(client, admin):
    for _ in range(10):
        assert login(client, password="sandi-salah-123").status_code == 401
    # Setelah 10 kali gagal, sandi benar pun ditolak sementara.
    r = login(client)
    assert r.status_code == 429


def test_rate_limiter_window_expires_and_does_not_grow(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.auth.time.monotonic", lambda: now[0])
    limiter = LoginRateLimiter(max_failures=2, window_s=60)

    # Cek status IP yang belum pernah gagal tidak menyimpan apa pun.
    assert limiter.is_blocked("10.0.0.1") is False
    assert limiter._failures == {}

    limiter.record_failure("10.0.0.2")
    limiter.record_failure("10.0.0.2")
    assert limiter.is_blocked("10.0.0.2") is True

    # Setelah jendela lewat, blokir lepas dan entri dibuang.
    now[0] += 61
    assert limiter.is_blocked("10.0.0.2") is False
    assert limiter._failures == {}


def test_logout_clears_cookie(client, admin):
    assert login(client).status_code == 200
    r = client.post("/api/auth/logout")
    assert r.status_code == 204
    assert 'atc_admin=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]
    assert client.get("/api/auth/me").status_code == 401


# --- Validitas token ---------------------------------------------------------


def test_password_change_invalidates_existing_sessions(client, admin, monkeypatch):
    assert login(client).status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    assert run_cli(monkeypatch, ["set-admin-password", "--password-stdin"], "sandi-baru-456\n") == 0
    assert client.get("/api/auth/me").status_code == 401
    assert login(client, password="sandi-baru-456").status_code == 200


def test_tampered_cookie_rejected(client, admin):
    assert login(client).status_code == 200
    token = client.cookies.get("atc_admin")
    client.cookies.clear()
    client.cookies.set("atc_admin", token[:-2] + ("AA" if not token.endswith("AA") else "BB"))
    assert client.get("/api/auth/me").status_code == 401


def test_token_signed_with_other_key_rejected(client, admin):
    principal = Principal("admin", "admin", credential_fingerprint(admin_row().password_hash))
    client.cookies.set("atc_admin", issue_token("x" * 48, principal))
    assert client.get("/api/auth/me").status_code == 401


def test_token_for_other_role_rejected(client, admin):
    principal = Principal("tablet", "admin", credential_fingerprint(admin_row().password_hash))
    client.cookies.set("atc_admin", issue_token(SECRET, principal))
    assert client.get("/api/auth/me").status_code == 401


def test_expired_token_rejected(client, admin, monkeypatch):
    principal = Principal("admin", "admin", credential_fingerprint(admin_row().password_hash))
    issued_at = int(time.time()) - int(get_settings().session_hours * 3600) - 60
    with monkeypatch.context() as m:
        m.setattr(TimestampSigner, "get_timestamp", lambda self: issued_at)
        old_token = issue_token(SECRET, principal)
    client.cookies.set("atc_admin", old_token)
    assert client.get("/api/auth/me").status_code == 401
    # Token yang sama tanpa batas umur sebenarnya sah -> penolakan karena kedaluwarsa.
    assert read_token(SECRET, old_token, max_age_s=10**9) == principal


def test_hash_is_salted():
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


# --- Route admin terlindungi -----------------------------------------------


def test_admin_system_requires_login(client, admin):
    assert client.get("/api/admin/system").status_code == 401
    assert login(client).status_code == 200
    r = client.get("/api/admin/system")
    assert r.status_code == 200
    disk = r.json()["disk"]
    assert disk["free_gb"] >= 0 and disk["total_gb"] > 0
    assert isinstance(disk["enough"], bool)


def test_every_admin_route_requires_login(app_db, admin):
    """Pengaman untuk C5–C8: route baru di /api/admin otomatis wajib login."""
    app = create_app()
    client = TestClient(app)
    # Diambil dari skema OpenAPI karena FastAPI menyimpan router yang di-include
    # secara bertingkat (bukan daftar route datar di app.routes).
    admin_routes = [
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/api/admin")
        for method in operations
    ]
    assert admin_routes
    for method, path in admin_routes:
        url = path.replace("{", "").replace("}", "")  # parameter path diisi nilai sembarang
        r = client.request(method, url)
        assert r.status_code == 401, (method, path, r.status_code)


def test_public_endpoints_stay_public(client):
    for path in ("/api/health", "/api/time", "/api/ui-config"):
        assert client.get(path).status_code == 200
