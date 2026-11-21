"""Konfigurasi aplikasi dari environment (lihat arsitektur §17.3).

Nilai dibaca dari variabel environment atau file `.env` di akar repo.
Default di sini ditujukan untuk pengembangan lokal; produksi (Fedora)
wajib mengisi nilai lewat environment/systemd.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# server/app/config.py -> akar repo = parents[2]
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "var"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = Field(default="development", alias="ATC_ENVIRONMENT")

    # Direktori data & database (dipakai mulai C3).
    data_dir: Path = Field(default=DEFAULT_DATA_DIR, alias="ATC_DATA_DIR")
    recordings_dir: Path | None = Field(default=None, alias="ATC_RECORDINGS_DIR")
    db_path: Path | None = Field(default=None, alias="ATC_DB_PATH")

    # Rahasia untuk cookie/token (dipakai mulai C4). Tidak boleh di-commit.
    secret_key: str | None = Field(default=None, alias="ATC_SECRET_KEY")
    # Masa berlaku login (jam) dan atribut Secure cookie. Bila ATC_COOKIE_SECURE
    # tidak diisi: Secure aktif di luar mode development (produksi lewat HTTPS Caddy).
    session_hours: float = Field(default=12.0, gt=0, alias="ATC_SESSION_HOURS")
    cookie_secure_raw: bool | None = Field(default=None, alias="ATC_COOKIE_SECURE")

    # Meja = nama path MediaMTX (dipakai mulai C2/C6).
    stations_raw: str = Field(default="meja1,meja2", alias="ATC_STATIONS")
    mediamtx_api_url: str = Field(default="http://127.0.0.1:9997", alias="MEDIAMTX_API_URL")

    display_tz: str = Field(default="Asia/Jakarta", alias="ATC_DISPLAY_TZ")
    min_free_disk_gb: float = Field(default=20.0, alias="ATC_MIN_FREE_DISK_GB")
    # Model shift (arsitektur §5, §17.5): 1 shift = 2 sesi × ATC_SESSION_MIN menit.
    # Sesi 1 berakhir di menit ke-N (sejak segmen pertama); sesi 2 berjalan N menit sejak
    # pergantian selesai, lalu auto-stop (keputusan 19/11).
    session_min: int = Field(default=60, gt=0, le=720, alias="ATC_SESSION_MIN")
    # Mode uji: izinkan durasi sesi dipercepat per shift; shift seperti itu diberi label uji.
    test_mode: bool = Field(default=False, alias="ATC_TEST_MODE")
    # Masa pergantian operator di akhir sesi 1 (keputusan 19/11): sesi 2 dimulai saat peneliti
    # menekan "Pergantian selesai", atau otomatis setelah batas ini (detik). Auto-stop = awal sesi 2 + N.
    handover_timeout_s: int = Field(default=120, ge=10, le=1800, alias="ATC_HANDOVER_TIMEOUT_S")
    # Masa berlaku tautan tablet per meja (K1). Bawaan 168 jam = STATION_TOKEN_TTL_HOURS branch kuesioner.
    tablet_link_ttl_hours: int = Field(default=168, ge=1, le=24 * 365, alias="ATC_TABLET_LINK_TTL_HOURS")
    # PVT (K2): durasi tes selain 180 dtk HANYA berlaku bila ATC_TEST_MODE aktif (protokol diberi
    # label pvt-b-web-TEST). Sama dengan PVT_TEST_DURATION_SECONDS branch kuesioner (5..600).
    pvt_test_duration_s: int | None = Field(default=None, ge=5, le=600, alias="ATC_PVT_TEST_DURATION_S")
    # Kamera per meja dipilih dari dashboard (C9): daftar perangkat dari folder by-path v4l2 (Linux).
    v4l_by_path_dir: Path = Field(default=Path("/dev/v4l/by-path"), alias="ATC_V4L_BY_PATH_DIR")
    sysfs_video_dir: Path = Field(default=Path("/sys/class/video4linux"), alias="ATC_SYSFS_VIDEO_DIR")

    @field_validator("data_dir", "recordings_dir", "db_path", mode="after")
    @classmethod
    def _resolve_relative_to_repo(cls, value: Path | None) -> Path | None:
        # Path relatif (mis. "./var" di .env) dihitung dari akar repo, bukan dari
        # direktori kerja, agar hasilnya sama di mana pun uvicorn dijalankan.
        if value is not None and not value.is_absolute():
            return (REPO_ROOT / value).resolve()
        return value

    @property
    def is_development(self) -> bool:
        return self.environment.strip().lower() == "development"

    @property
    def cookie_secure(self) -> bool:
        if self.cookie_secure_raw is not None:
            return self.cookie_secure_raw
        return not self.is_development

    @property
    def stations(self) -> list[str]:
        return [s.strip() for s in self.stations_raw.split(",") if s.strip()]

    @property
    def resolved_recordings_dir(self) -> Path:
        return self.recordings_dir or self.data_dir / "recordings"

    @property
    def camera_devices_file(self) -> Path:
        """Pilihan kamera dari dashboard; dibaca deploy/atc-camera.sh (mengalahkan /etc/atc/cameras.env)."""
        return self.data_dir / "camera-devices.env"

    @property
    def resolved_db_path(self) -> Path:
        return self.db_path or self.data_dir / "data" / "atc.sqlite3"


@lru_cache
def get_settings() -> Settings:
    return Settings()


