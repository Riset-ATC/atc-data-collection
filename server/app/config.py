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

# Kamera per meja (28/11): `wajah` = path `<meja>` (dengan mic), `atas` = path `<meja>_atas`.
CAMERA_FACE = "wajah"
CAMERA_TOP = "atas"
TOP_SUFFIX = "_atas"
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
    # Kamera atas (28/11): tiap meja punya kamera kedua yang menyorot mouse/keyboard, path MediaMTX
    # `<meja>_atas` (tanpa audio). Opsional saat start: shift cukup menunggu kamera wajah.
    top_cameras: bool = Field(default=True, alias="ATC_TOP_CAMERAS")
    mediamtx_api_url: str = Field(default="http://127.0.0.1:9997", alias="MEDIAMTX_API_URL")

    display_tz: str = Field(default="Asia/Jakarta", alias="ATC_DISPLAY_TZ")
    min_free_disk_gb: float = Field(default=20.0, alias="ATC_MIN_FREE_DISK_GB")
    # Model shift (arsitektur §5, §17.5; sesi fleksibel 24/11): sesi berganti hanya saat peneliti
    # menekan "Ganti sesi" (operator bertukar meja); jumlah sesi per shift tidak dibatasi.
    # ATC_SESSION_MIN = durasi sesi acuan: Monitor memberi tanda bila sesi sudah sepanjang ini
    # (tanpa pergantian otomatis).
    session_min: int = Field(default=60, gt=0, le=720, alias="ATC_SESSION_MIN")
    # Batas pengaman: shift berhenti otomatis setelah sekian jam sejak rekaman mulai (24/11).
    shift_max_hours: int = Field(default=8, ge=1, le=24, alias="ATC_SHIFT_MAX_HOURS")
    # Mode uji: izinkan durasi sesi acuan dan batas shift dipercepat per shift; shift diberi label uji.
    test_mode: bool = Field(default=False, alias="ATC_TEST_MODE")
    # KSS diarsipkan (keputusan tim 30/11): responden cukup mengisi SP-7. Kode & kolom KSS tetap ada;
    # true = KSS dipakai lagi (tablet menampilkan KSS + SP-7, submit wajib keduanya).
    questionnaire_kss: bool = Field(default=False, alias="ATC_QUESTIONNAIRE_KSS")
    # Masa berlaku tautan tablet per meja (K1). Bawaan 168 jam = STATION_TOKEN_TTL_HOURS branch kuesioner.
    tablet_link_ttl_hours: int = Field(default=168, ge=1, le=24 * 365, alias="ATC_TABLET_LINK_TTL_HOURS")
    # PVT (K2): durasi tes selain 180 dtk HANYA berlaku bila ATC_TEST_MODE aktif (protokol diberi
    # label pvt-b-web-TEST). Sama dengan PVT_TEST_DURATION_SECONDS branch kuesioner (5..600).
    pvt_test_duration_s: int | None = Field(default=None, ge=5, le=600, alias="ATC_PVT_TEST_DURATION_S")
    # Kamera per meja dipilih dari dashboard (C9): daftar perangkat dari folder by-path v4l2 (Linux).
    v4l_by_path_dir: Path = Field(default=Path("/dev/v4l/by-path"), alias="ATC_V4L_BY_PATH_DIR")
    sysfs_video_dir: Path = Field(default=Path("/sys/class/video4linux"), alias="ATC_SYSFS_VIDEO_DIR")
    # Target encoder kamera (redesign 4/12): sama dengan variabel di /etc/atc/cameras.env yang dibaca
    # deploy/atc-camera.sh; API membacanya lewat EnvironmentFile agar dashboard bisa menulis "FPS 27 / 30".
    cam_bitrate_raw: str = Field(default="4000k", alias="ATC_CAM_BITRATE")
    cam_framerate: int = Field(default=30, ge=1, le=120, alias="ATC_CAM_FRAMERATE")
    # FPS nyata per kamera (redesign 4/12): ffprobe membaca RTSP lokal tanpa decode, bergiliran.
    fps_probe: bool = Field(default=True, alias="ATC_FPS_PROBE")
    fps_probe_interval_s: int = Field(default=10, ge=5, le=300, alias="ATC_FPS_PROBE_INTERVAL_S")
    fps_probe_window_s: float = Field(default=2.0, ge=0.5, le=10, alias="ATC_FPS_PROBE_WINDOW_S")
    ffprobe_bin: str = Field(default="ffprobe", alias="ATC_FFPROBE_BIN")
    mediamtx_rtsp_url: str = Field(default="rtsp://127.0.0.1:8554", alias="MEDIAMTX_RTSP_URL")
    # Riwayat CPU/RAM/FPS untuk grafik halaman Sistem: sampel tiap interval, disimpan 1 jam di memori.
    metrics_sampler: bool = Field(default=True, alias="ATC_METRICS_SAMPLER")
    metrics_interval_s: int = Field(default=10, ge=2, le=300, alias="ATC_METRICS_INTERVAL_S")
    metrics_window_s: int = Field(default=3600, ge=60, le=24 * 3600, alias="ATC_METRICS_WINDOW_S")

    @property
    def cam_bitrate_kbps(self) -> int | None:
        """"4000k" / "4M" / "4000000" → kbps; None bila formatnya tidak dikenali."""
        raw = self.cam_bitrate_raw.strip().lower()
        try:
            if raw.endswith("k"):
                return round(float(raw[:-1]))
            if raw.endswith("m"):
                return round(float(raw[:-1]) * 1000)
            return round(float(raw) / 1000)
        except ValueError:
            return None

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
    def camera_paths(self) -> list[str]:
        """Semua path MediaMTX kamera: per meja `<meja>` (wajah) lalu `<meja>_atas` (bila aktif)."""
        paths = []
        for station in self.stations:
            paths.append(station)
            if self.top_cameras:
                paths.append(station + TOP_SUFFIX)
        return paths

    def path_info(self, path: str | None) -> tuple[str, str] | None:
        """Path MediaMTX → (meja, kamera `wajah`/`atas`); None bila bukan path kamera yang dikenal."""
        if path in self.stations:
            return path, CAMERA_FACE
        if self.top_cameras and path and path.endswith(TOP_SUFFIX) and path[: -len(TOP_SUFFIX)] in self.stations:
            return path[: -len(TOP_SUFFIX)], CAMERA_TOP
        return None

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


