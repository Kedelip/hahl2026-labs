"""Prometheus metrics.

FastAPI does not expose metrics out of the box, so they are produced in code
with the official `prometheus_client` library:

  http_requests_total{method,path,status}        Counter   -> requests per second
  http_request_duration_seconds{method,path}     Histogram -> latency percentiles, average response time
  http_requests_in_progress                      Gauge     -> concurrency
  app_cgroup_*                                   container CPU / memory usage, limits and CPU throttling,
                                                 read from the cgroup filesystem (see CgroupCollector)

With WORKERS>1 the library works in multiprocess mode (PROMETHEUS_MULTIPROC_DIR):
every worker writes its values to files and /metrics returns the aggregate.
"""

import os
import time
from collections.abc import Iterator
from pathlib import Path

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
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
    multiprocess_mode="livesum",
)
APP_INFO = Gauge("app_info", "Application build information", ["version"], multiprocess_mode="max")
APP_INFO.labels(version=__version__).set(1)


class CgroupCollector(Collector):
    """Container resource usage read from the cgroup filesystem (v2, with v1 fallback).

    These are the numbers Docker itself enforces: `--cpus` becomes a CPU quota
    (cpu.max) and `--memory` becomes memory.max. When the quota is exhausted the
    kernel throttles the container, which is visible in nr_throttled.
    """

    def __init__(self, root: str = "/sys/fs/cgroup") -> None:
        self.root = Path(root)

    def _read(self, relative: str) -> str | None:
        try:
            return (self.root / relative).read_text().strip()
        except OSError:
            return None

    @staticmethod
    def _stat(text: str | None) -> dict[str, int]:
        result: dict[str, int] = {}
        for line in (text or "").splitlines():
            key, _, value = line.partition(" ")
            if value.strip().lstrip("-").isdigit():
                result[key] = int(value)
        return result

    def _v2(self) -> dict[str, float] | None:
        cpu_stat = self._stat(self._read("cpu.stat"))
        if "usage_usec" not in cpu_stat:
            return None
        data: dict[str, float] = {
            "cpu_usage": cpu_stat["usage_usec"] / 1e6,
            "cpu_periods": cpu_stat.get("nr_periods", 0),
            "cpu_throttled_periods": cpu_stat.get("nr_throttled", 0),
            "cpu_throttled_seconds": cpu_stat.get("throttled_usec", 0) / 1e6,
        }
        cpu_max = (self._read("cpu.max") or "").split()
        if len(cpu_max) == 2 and cpu_max[0] != "max":
            data["cpu_limit"] = int(cpu_max[0]) / int(cpu_max[1])
        memory = self._read("memory.current")
        if memory is not None:
            data["memory_usage"] = int(memory)
        memory_max = self._read("memory.max")
        if memory_max not in (None, "max"):
            data["memory_limit"] = int(memory_max)
        return data

    def _v1(self) -> dict[str, float] | None:
        usage = self._read("cpuacct/cpuacct.usage")
        if usage is None:
            return None
        cpu_stat = self._stat(self._read("cpu/cpu.stat"))
        data: dict[str, float] = {
            "cpu_usage": int(usage) / 1e9,
            "cpu_periods": cpu_stat.get("nr_periods", 0),
            "cpu_throttled_periods": cpu_stat.get("nr_throttled", 0),
            "cpu_throttled_seconds": cpu_stat.get("throttled_time", 0) / 1e9,
        }
        quota = self._read("cpu/cpu.cfs_quota_us")
        period = self._read("cpu/cpu.cfs_period_us")
        if quota and period and int(quota) > 0:
            data["cpu_limit"] = int(quota) / int(period)
        memory = self._read("memory/memory.usage_in_bytes")
        if memory is not None:
            data["memory_usage"] = int(memory)
        memory_max = self._read("memory/memory.limit_in_bytes")
        if memory_max is not None and int(memory_max) < 1 << 60:
            data["memory_limit"] = int(memory_max)
        return data

    def collect(self) -> Iterator[Metric]:
        try:
            data = self._v2() or self._v1()
        except (ValueError, ZeroDivisionError):
            data = None
        if not data:
            return
        counters = {
            "cpu_usage": ("app_cgroup_cpu_usage_seconds", "CPU time consumed by the container"),
            "cpu_periods": ("app_cgroup_cpu_periods", "CPU quota enforcement periods elapsed"),
            "cpu_throttled_periods": (
                "app_cgroup_cpu_throttled_periods",
                "Periods in which the container was throttled (CPU quota exhausted)",
            ),
            "cpu_throttled_seconds": ("app_cgroup_cpu_throttled_seconds", "Total time the container was throttled"),
        }
        gauges = {
            "cpu_limit": ("app_cgroup_cpu_limit_cores", "CPU limit of the container in cores"),
            "memory_usage": ("app_cgroup_memory_usage_bytes", "Memory used by the container"),
            "memory_limit": ("app_cgroup_memory_limit_bytes", "Memory limit of the container"),
        }
        for key, (name, doc) in counters.items():
            if key in data:
                yield CounterMetricFamily(name, doc, value=data[key])
        for key, (name, doc) in gauges.items():
            if key in data:
                yield GaugeMetricFamily(name, doc, value=data[key])


if "PROMETHEUS_MULTIPROC_DIR" in os.environ:
    # Several worker processes: aggregate their metric files on every scrape.
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)
else:
    # Single process: default registry, including process_* and python_* collectors.
    registry = REGISTRY
registry.register(CgroupCollector())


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
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
