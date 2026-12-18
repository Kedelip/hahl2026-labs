"""Prometheus metrics.

FastAPI does not expose metrics out of the box, so HTTP metrics are produced
by the ASGI middleware below with the official `prometheus_client` library:

  http_requests_total{method,path,status}        Counter   -> requests per second
  http_request_duration_seconds{method,path}     Histogram -> latency percentiles, average response time
  http_requests_in_progress                      Gauge     -> concurrency

Process metrics (process_cpu_seconds_total, process_resident_memory_bytes,
python_gc_*, ...) come from the default collectors of `prometheus_client`.
"""

import time

from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, Counter, Gauge, Histogram, generate_latest
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import __version__

METRICS_PATH = "/metrics"

LATENCY_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total number of HTTP requests",
    ["method", "path", "status"],
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=LATENCY_BUCKETS,
)
HTTP_IN_PROGRESS = Gauge(
    "http_requests_in_progress",
    "Number of HTTP requests currently being processed",
)
APP_INFO = Gauge("app_info", "Application build information", ["version"])
APP_INFO.labels(version=__version__).set(1)


class PrometheusMiddleware:
    """Pure ASGI middleware that records count and duration of every request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == METRICS_PATH:
            await self.app(scope, receive, send)
            return

        status = 500
        started = time.perf_counter()
        HTTP_IN_PROGRESS.inc()

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed = time.perf_counter() - started
            HTTP_IN_PROGRESS.dec()
            # Route template (e.g. /api/v1/notes) keeps label cardinality bounded.
            route = scope.get("route")
            path = getattr(route, "path", None) or "unmatched"
            method = scope["method"]
            HTTP_REQUESTS.labels(method=method, path=path, status=str(status)).inc()
            HTTP_DURATION.labels(method=method, path=path).observe(elapsed)


async def metrics_endpoint() -> Response:
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
