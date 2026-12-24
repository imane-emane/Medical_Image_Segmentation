"""Application settings, loaded from environment variables or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# .../backend  (this file is backend/app/core/config.py)
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """All tunable values of the backend.

    Every field can be overridden with an environment variable of the same
    name (case-insensitive), or through backend/.env.
    """

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- General ----
    app_name: str = "Segmentation Backend"
    app_version: str = "1.0.0"
    debug: bool = False

    # ---- Database ----
    # PostgreSQL by default (psycopg 3 driver). SQLite URLs also work for quick tests.
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/segmentation"

    # ---- CORS ----
    # "*" allows every origin; otherwise comma separated, e.g. http://localhost:5500,http://localhost:3000
    cors_origins: str = "*"

    # ---- Storage ----
    storage_dir: Path = BACKEND_DIR / "storage"
    upload_dir_name: str = "uploads"
    mask_dir_name: str = "masks"

    # ---- Upload validation ----
    max_upload_mb: float = 10.0
    allowed_image_types: str = "image/png,image/jpeg"
    max_image_pixels: int = 40_000_000  # protects against decompression bombs

    # ---- Auth / sessions ----
    session_ttl_hours: int = 24
    guest_username: str = "guest"

    # ---- Machine learning service ----
    ml_service_url: str = "http://localhost:8001"
    ml_timeout_seconds: float = 60.0
    ml_api_key: str | None = None
    # When the ML service is down, fall back to a simple threshold segmenter.
    ml_fallback_enabled: bool = True
    ml_fallback_pixel_size_mm: float = 0.1
    ml_fallback_slice_thickness_mm: float = 0.5

    # ---- Optional bootstrap admin (created at startup when all three are set) ----
    admin_username: str | None = None
    admin_email: str | None = None
    admin_password: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a list. `["*"]` means allow every origin."""
        if self.cors_origins.strip().startswith("["):
            # Also accept a JSON list such as ["http://a", "http://b"]
            import json

            try:
                parsed = json.loads(self.cors_origins)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except ValueError:
                pass
        return [part.strip() for part in self.cors_origins.split(",") if part.strip()] or ["*"]

    @property
    def allowed_types(self) -> list[str]:
        """Allowed MIME types as a lowercase list."""
        return [part.strip().lower() for part in self.allowed_image_types.split(",") if part.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    @property
    def upload_dir(self) -> Path:
        return self.storage_dir / self.upload_dir_name

    @property
    def mask_dir(self) -> Path:
        return self.storage_dir / self.mask_dir_name

    def ensure_directories(self) -> None:
        """Create storage folders if they do not exist yet (idempotent)."""
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.mask_dir.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Return the single cached Settings instance."""
    return Settings()