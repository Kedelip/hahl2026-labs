"""Entry point: `python -m app`.

Runs uvicorn in-process, so the Python process is PID 1 inside the container
and receives SIGTERM from `docker stop` directly.
"""

import logging
import signal
from types import FrameType

import uvicorn

from app.config import settings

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


def main() -> None:
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    config = uvicorn.Config(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        access_log=settings.access_log,
        timeout_graceful_shutdown=settings.shutdown_timeout,
    )
    GracefulServer(config).run()


if __name__ == "__main__":
    main()
