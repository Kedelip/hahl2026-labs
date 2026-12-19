"""Application settings, read once from environment variables."""

import logging
import os
from dataclasses import dataclass


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    host: str = os.getenv("APP_HOST", "0.0.0.0")
    port: int = int(os.getenv("APP_PORT", "8000"))
    log_level: str = os.getenv("LOG_LEVEL", "info")
    access_log: bool = _bool("ACCESS_LOG", True)
    # Number of worker processes. One Python process uses at most one CPU core,
    # so vertical scaling beyond 1 core requires WORKERS > 1.
    workers: int = max(1, int(os.getenv("WORKERS", "1")))
    # How long uvicorn waits for in-flight requests after SIGTERM (seconds).
    shutdown_timeout: int = int(os.getenv("SHUTDOWN_TIMEOUT", "5"))

    db_host: str = os.getenv("DB_HOST", "localhost")
    db_port: int = int(os.getenv("DB_PORT", "5432"))
    db_user: str = os.getenv("DB_USER", "app")
    db_password: str = os.getenv("DB_PASSWORD", "app")
    db_name: str = os.getenv("DB_NAME", "app")
    db_pool_size: int = int(os.getenv("DB_POOL_SIZE", "10"))
    # Connect / query timeout for health checks (seconds).
    db_timeout: float = float(os.getenv("DB_TIMEOUT", "2"))


settings = Settings()


def setup_logging() -> None:
    """Idempotent logging setup (called in the launcher and in every worker)."""
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
