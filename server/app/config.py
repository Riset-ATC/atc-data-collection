"""Konfigurasi dari environment atau `.env` di akar repo. Default untuk pengembangan lokal."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

# Path MediaMTX: kamera wajah = `<meja>` (dengan mic), kamera atas = `<meja>_atas`.
CAMERA_FACE = "wajah"
CAMERA_TOP = "atas"
TOP_SUFFIX = "_atas"
# Kamera jarak jauh khusus uji: laptop mengirim video ke path ini lewat SSH (tools/kirim_kamera_jarak_jauh.sh)
REMOTE_PATHS = ("jauh1",)
DEFAULT_DATA_DIR = REPO_ROOT / "var"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = Field(default="development", alias="ATC_ENVIRONMENT")

    data_dir: Path = Field(default=DEFAULT_DATA_DIR, alias="ATC_DATA_DIR")
    recordings_dir: Path | None = Field(default=None, alias="ATC_RECORDINGS_DIR")
    db_path: Path | None = Field(default=None, alias="ATC_DB_PATH")

    # Kunci untuk autentikasi dan token privat
    secret_key: str | None = Field(default=None, alias="ATC_SECRET_KEY")
    # Cookie Secure: bila kosong, aktif di luar mode development
    session_hours: float = Field(default=12.0, gt=0, alias="ATC_SESSION_HOURS")
    cookie_secure_raw: bool | None = Field(default=None, alias="ATC_COOKIE_SECURE")

    # Nama meja = nama path MediaMTX
    stations_raw: str = Field(default="meja1,meja2", alias="ATC_STATIONS")
    # Kamera kedua per meja (mouse/keyboard), tidak wajib saat shift mulai
    top_cameras: bool = Field(default=True, alias="ATC_TOP_CAMERAS")
    # Hanya untuk uji: tampilkan "Kamera jarak jauh" (REMOTE_PATHS) di pilihan kamera
    remote_camera: bool = Field(default=False, alias="ATC_REMOTE_CAMERA")
    mediamtx_api_url: str = Field(default="http://127.0.0.1:9997", alias="MEDIAMTX_API_URL")

    display_tz: str = Field(default="Asia/Jakarta", alias="ATC_DISPLAY_TZ")
    min_free_disk_gb: float = Field(default=20.0, alias="ATC_MIN_FREE_DISK_GB")
    # Durasi sesi acuan; dashboard memberi tanda bila terlampaui (sesi tidak berganti otomatis)
    session_min: int = Field(default=60, gt=0, le=720, alias="ATC_SESSION_MIN")
    # Shift berhenti otomatis setelah sekian jam merekam
    shift_max_hours: int = Field(default=8, ge=1, le=24, alias="ATC_SHIFT_MAX_HOURS")
    # Mode uji: durasi sesi, batas shift, dan PVT boleh dipersingkat
    test_mode: bool = Field(default=False, alias="ATC_TEST_MODE")
    # true = tablet menampilkan KSS selain SP-7
    questionnaire_kss: bool = Field(default=False, alias="ATC_QUESTIONNAIRE_KSS")
    # Masa berlaku tautan tablet per meja
    tablet_link_ttl_hours: int = Field(default=168, ge=1, le=24 * 365, alias="ATC_TABLET_LINK_TTL_HOURS")
    # Durasi PVT selain 180 detik, hanya berlaku di mode uji
    pvt_test_duration_s: int | None = Field(default=None, ge=5, le=600, alias="ATC_PVT_TEST_DURATION_S")
    # Sumber daftar kamera USB untuk dipilih di dashboard
    v4l_by_path_dir: Path = Field(default=Path("/dev/v4l/by-path"), alias="ATC_V4L_BY_PATH_DIR")
    sysfs_video_dir: Path = Field(default=Path("/sys/class/video4linux"), alias="ATC_SYSFS_VIDEO_DIR")
    # auto = V4L2 bila folder by-path ada, DirectShow di Windows
    camera_backend: str = Field(default="auto", pattern="^(auto|v4l|dshow)$", alias="ATC_CAMERA_BACKEND")
    proc_asound_dir: Path = Field(default=Path("/proc/asound"), alias="ATC_PROC_ASOUND_DIR")
    ffmpeg_bin: str = Field(default="ffmpeg", alias="ATC_FFMPEG_BIN")
    # Gimbal kamera (OBSBOT) lewat kontrol UVC: v4l2-ctl dari paket v4l-utils
    v4l2ctl_bin: str = Field(default="v4l2-ctl", alias="ATC_V4L2CTL_BIN")
    # Posisi tersimpan dipasang ulang sekian detik setelah stream kamera tersedia (gimbal OBSBOT
    # berkalibrasi sendiri setelah mendapat daya), lalu sekali lagi sebagai cadangan; 0 = tanpa cadangan
    gimbal_restore_delay_s: float = Field(default=8.0, ge=0, le=120, alias="ATC_GIMBAL_RESTORE_DELAY_S")
    gimbal_restore_retry_s: float = Field(default=12.0, ge=0, le=300, alias="ATC_GIMBAL_RESTORE_RETRY_S")
    # Mode capture di Windows (di Linux dibaca deploy/atc-camera.sh dari cameras.env)
    cam_input_format: str = Field(default="mjpeg", alias="ATC_CAM_INPUT_FORMAT")
    cam_capture_size: str = Field(default="1280x720", pattern=r"^\d+x\d+$", alias="ATC_CAM_CAPTURE_SIZE")
    cam_audio: str = Field(default="auto", alias="ATC_CAM_AUDIO")
    cam_audio_bitrate: str = Field(default="64k", alias="ATC_CAM_AUDIO_BITRATE")
    # Target encoder, dibaca dari /etc/atc/cameras.env yang sama dengan deploy/atc-camera.sh
    cam_bitrate_raw: str = Field(default="4000k", alias="ATC_CAM_BITRATE")
    cam_framerate: int = Field(default=30, ge=1, le=120, alias="ATC_CAM_FRAMERATE")
    # Pengukuran FPS nyata per kamera lewat ffprobe
    fps_probe: bool = Field(default=True, alias="ATC_FPS_PROBE")
    fps_probe_interval_s: int = Field(default=10, ge=5, le=300, alias="ATC_FPS_PROBE_INTERVAL_S")
    fps_probe_window_s: float = Field(default=2.0, ge=0.5, le=10, alias="ATC_FPS_PROBE_WINDOW_S")
    ffprobe_bin: str = Field(default="ffprobe", alias="ATC_FFPROBE_BIN")
    mediamtx_rtsp_url: str = Field(default="rtsp://127.0.0.1:8554", alias="MEDIAMTX_RTSP_URL")
    # Riwayat CPU/RAM/FPS di memori untuk grafik halaman Sistem
    metrics_sampler: bool = Field(default=True, alias="ATC_METRICS_SAMPLER")
    metrics_interval_s: int = Field(default=10, ge=2, le=300, alias="ATC_METRICS_INTERVAL_S")
    metrics_window_s: int = Field(default=3600, ge=60, le=24 * 3600, alias="ATC_METRICS_WINDOW_S")
    # Pelabelan mata (proses terpisah `python -m app.labeling run`); kosong = ATC_DATA_DIR/labeling-config.json
    labeling_config_raw: Path | None = Field(default=None, alias="ATC_LABELING_CONFIG")
    face_model_raw: Path | None = Field(default=None, alias="ATC_FACE_LANDMARKER_MODEL")
    # Log kondisi server (CPU, RAM, suhu, daya, kamera) dari atc-condition-log.service (22/12)
    condition_log_path: Path = Field(default=Path("/var/log/atc-kondisi-server.csv"), alias="ATC_CONDITION_LOG")
    # Unggah rekaman shift ke Google Drive lewat rclone (22/12). Kosong = fitur nonaktif.
    drive_folder_id: str = Field(default="", alias="ATC_DRIVE_FOLDER_ID")
    drive_remote: str = Field(default="atcdrive", alias="ATC_DRIVE_REMOTE")
    rclone_bin: str = Field(default="rclone", alias="ATC_RCLONE_BIN")
    rclone_config_raw: Path | None = Field(default=None, alias="ATC_RCLONE_CONFIG")
    drive_transfers: int = Field(default=2, ge=1, le=8, alias="ATC_DRIVE_TRANSFERS")
    # Batas kecepatan upload, format rclone (mis. "4M" = 4 MiB/s); kosong = tanpa batas
    drive_bwlimit: str = Field(default="", alias="ATC_DRIVE_BWLIMIT")

    @property
    def cam_bitrate_kbps(self) -> int | None:
        """"4000k" / "4M" / "4000000" → kbps."""
        raw = self.cam_bitrate_raw.strip().lower()
        try:
            if raw.endswith("k"):
                return round(float(raw[:-1]))
            if raw.endswith("m"):
                return round(float(raw[:-1]) * 1000)
            return round(float(raw) / 1000)
        except ValueError:
            return None

    @field_validator("data_dir", "recordings_dir", "db_path", "labeling_config_raw", "face_model_raw", "rclone_config_raw", mode="after")
    @classmethod
    def _resolve_relative_to_repo(cls, value: Path | None) -> Path | None:
        # Path relatif dihitung dari akar repo, bukan direktori kerja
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
        """Semua path kamera, urut per meja: wajah lalu atas."""
        paths = []
        for station in self.stations:
            paths.append(station)
            if self.top_cameras:
                paths.append(station + TOP_SUFFIX)
        return paths

    @property
    def remote_paths(self) -> tuple[str, ...]:
        """Path penerima kamera jarak jauh; kosong bila ATC_REMOTE_CAMERA mati."""
        return REMOTE_PATHS if self.remote_camera else ()

    def path_info(self, path: str | None) -> tuple[str, str] | None:
        """Path MediaMTX → (meja, `wajah`/`atas`), atau None."""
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
        """Pilihan kamera dari dashboard; mengalahkan /etc/atc/cameras.env."""
        return self.data_dir / "camera-devices.env"

    @property
    def resolved_db_path(self) -> Path:
        return self.db_path or self.data_dir / "data" / "atc.sqlite3"

    @property
    def labeling_dir(self) -> Path:
        """Data per frame dan status proses pelabelan; sengaja di luar folder rekaman."""
        return self.data_dir / "labeling"

    @property
    def labeling_config_path(self) -> Path:
        return self.labeling_config_raw or self.data_dir / "labeling-config.json"

    @property
    def resolved_rclone_config(self) -> Path:
        """Berkas rclone.conf (berisi token Google); harus bisa ditulis user layanan."""
        return self.rclone_config_raw or self.data_dir / "rclone" / "rclone.conf"

    @property
    def face_model_path(self) -> Path:
        return self.face_model_raw or REPO_ROOT / "bin" / "models" / "face_landmarker.task"


@lru_cache
def get_settings() -> Settings:
    return Settings()


