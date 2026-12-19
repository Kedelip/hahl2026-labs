"""Entry point: `python -m app`.

WORKERS=1 (default): uvicorn runs in-process, the Python process is PID 1 inside
the container and handles SIGTERM itself.

WORKERS>1: uvicorn's process supervisor is PID 1; on SIGTERM it stops the workers
gracefully. Prometheus metrics switch to multiprocess mode so that /metrics
returns values aggregated over all workers.
"""

import logging
import os
import shutil
import signal
from types import FrameType

import uvicorn

from app.config import settings, setup_logging

log = logging.getLogger("app")


class GracefulServer(uvicorn.Server):
    """uvicorn server with an explicit, logged SIGTERM/SIGINT handler."""

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        log.info(
            "Received %s: stop accepting connections, finish in-flight requests, exit",
            signal.Signals(sig).name,
        )
        # Sets should_exit; uvicorn then drains requests and runs lifespan shutdown.
        super().handle_exit(sig, frame)


def _prepare_multiprocess_metrics() -> None:
    """Must run before any worker imports prometheus_client."""
    path = os.environ.setdefault("PROMETHEUS_MULTIPROC_DIR", "/tmp/prometheus_multiproc")
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, exist_ok=True)


def main() -> None:
    setup_logging()
    options = dict(
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        access_log=settings.access_log,
        timeout_graceful_shutdown=settings.shutdown_timeout,
    )
    if settings.workers > 1:
        _prepare_multiprocess_metrics()
        log.info("Starting %d worker processes", settings.workers)
        uvicorn.run("app.main:app", workers=settings.workers, **options)
    else:
        GracefulServer(uvicorn.Config("app.main:app", **options)).run()


if __name__ == "__main__":
    main()
