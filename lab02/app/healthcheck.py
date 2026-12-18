"""Container health probe: `python -m app.healthcheck`.

Exit code 0 when GET /health returns 200, 1 otherwise.
(The slim base image has no curl/wget, so the probe is written in Python.)
"""

import os
import sys
import urllib.request


def main() -> int:
    port = os.getenv("APP_PORT", "8000")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2.8) as resp:
            return 0 if resp.status == 200 else 1
    except Exception:  # noqa: BLE001 - any failure means "unhealthy"
        return 1


if __name__ == "__main__":
    sys.exit(main())
