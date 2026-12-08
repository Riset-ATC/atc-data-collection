import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import make_engine

SERVER_DIR = Path(__file__).resolve().parents[1]


def alembic_config(db_path: Path) -> Config:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.attributes["db_path"] = str(db_path)
    cfg.attributes["configure_logger"] = False  # jangan ubah logging pytest
    return cfg


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Setiap test memakai direktori data sementara; data dev di `var/` tidak tersentuh."""
    from app import db as app_db
    from app.config import get_settings

    # Diset eksplisit (bukan dihapus): nilai di file .env lokal tetap terbaca
    # oleh pydantic-settings bila variabel environment-nya tidak ada.
    data_dir = tmp_path / "atc-data"
    monkeypatch.setenv("ATC_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ATC_RECORDINGS_DIR", str(data_dir / "recordings"))
    monkeypatch.setenv("ATC_DB_PATH", str(data_dir / "data" / "atc.sqlite3"))
    # Loop latar FPS (ffprobe) & sampler metrik tidak dijalankan di test.
    monkeypatch.setenv("ATC_FPS_PROBE", "false")
    monkeypatch.setenv("ATC_METRICS_SAMPLER", "false")
    # Daftar kamera tidak boleh bergantung pada perangkat mesin yang menjalankan test
    monkeypatch.setenv("ATC_CAMERA_BACKEND", "v4l")
    get_settings.cache_clear()
    app_db.reset_engine()
    yield
    app_db.reset_engine()
    get_settings.cache_clear()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "atc.sqlite3"


@pytest.fixture
def migrated_engine(db_path: Path) -> Iterator[Engine]:
    """Database baru yang dibuat HANYA lewat migrasi Alembic (bukan create_all)."""
    command.upgrade(alembic_config(db_path), "head")
    engine = make_engine(db_path)
    yield engine
    engine.dispose()


@pytest.fixture
def db(migrated_engine: Engine) -> Iterator[Session]:
    with sessionmaker(bind=migrated_engine, expire_on_commit=False)() as session:
        yield session


# ---- Aplikasi + login admin (dipakai test API) ------------------------------

SECRET = "s" * 48
PASSWORD = "sandi-rahasia-123"


@pytest.fixture
def app_db(monkeypatch):
    """Database aplikasi (sesuai settings) yang sudah dimigrasikan + secret key."""
    from app.config import get_settings

    monkeypatch.setenv("ATC_SECRET_KEY", SECRET)
    get_settings.cache_clear()
    command.upgrade(alembic_config(get_settings().resolved_db_path), "head")


def offline_mediamtx():
    """MediaMTX tiruan yang selalu gagal dihubungi: test tidak boleh menyentuh MediaMTX asli."""
    import httpx2

    from app.services.mediamtx import MediaMTXClient

    def refuse(request):
        raise httpx2.ConnectError("MediaMTX tidak dipakai dalam test ini")

    return MediaMTXClient("http://mediamtx.test", transport=httpx2.MockTransport(refuse))


@pytest.fixture
def client(app_db) -> TestClient:
    from app.main import create_app

    app = create_app()
    app.state.mediamtx = offline_mediamtx()
    return TestClient(app)


def run_cli(monkeypatch, argv: list[str], stdin: str = "") -> int:
    from app import cli

    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    return cli.main(argv)


@pytest.fixture
def admin(app_db, monkeypatch) -> None:
    assert run_cli(monkeypatch, ["set-admin-password", "--password-stdin"], PASSWORD + "\n") == 0


def login(client: TestClient, username: str = "admin", password: str = PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


@pytest.fixture
def admin_client(client, admin) -> TestClient:
    """Klien yang sudah login sebagai admin."""
    assert login(client).status_code == 200
    return client
