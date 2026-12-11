# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or root .env."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "Teliv"
    database_url: str = "postgresql+asyncpg://teliv:teliv_dev_change_me@localhost:5432/teliv"
    redis_url: str = "redis://localhost:6379/0"
    use_celery: bool = False

    teliv_master_key_b64: str = ""
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    duckdb_memory_limit: str = "2GB"
    duckdb_temp_dir: str = "./data/duckdb_temp"
    duckdb_threads: int = 0
    parquet_dir: str = "./data/parquet"

    teliv_max_upload_gb: int = 50
    teliv_allowed_data_dirs: str = ""

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    bootstrap_admin_email: str = "admin@teliv.io"
    bootstrap_admin_password: str = "TelivAdmin#2026!"

    # Email / SMTP Notifications (leaves Safe Outbox Mock Mode active when smtp_host is blank)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "teliv@localhost"
    smtp_tls: bool = True

    @property
    def max_upload_bytes(self) -> int:
        return max(1, int(self.teliv_max_upload_gb)) * 1024 * 1024 * 1024

    def get_allowed_data_dirs(self) -> list[Path]:
        """Return resolved directories permitted for zero-copy local file reads."""
        raw = (self.teliv_allowed_data_dirs or "").strip()
        if raw:
            return [Path(p.strip()).resolve() for p in raw.split(",") if p.strip()]
        default_data = (Path(__file__).resolve().parents[3] / "data").resolve()
        default_data.mkdir(parents=True, exist_ok=True)
        return [default_data]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
