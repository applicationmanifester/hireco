"""Prometheus metrics for Hireco.

Exposes a /metrics endpoint and decorators/middleware for tracking:
- HTTP request count and duration by endpoint/method/status
- Scraper success/failure counts by source
- Job ingestion rates
- Database operation latency

Usage:

    from app.metrics import setup_metrics, http_requests_total

    app = setup_metrics(app)   # adds /metrics endpoint + middleware

Or decorate scraper functions:

    @scraper_calls.labels(source="indeed").count_exceptions()
    async def scrape_indeed(): ...
"""

from __future__ import annotations

import logging
import time
from typing import Callable

try:
    from prometheus_client import (
        Counter,
        Gauge,
        Histogram,
        generate_latest,
        CONTENT_TYPE_LATEST,
    )
    _PROMETHEUS_AVAILABLE = True
except ImportError:  # pragma: no cover - prometheus optional in dev
    _PROMETHEUS_AVAILABLE = False

logger = logging.getLogger("hireco.metrics")

# ---------------------------------------------------------------------------
# Metric definitions (no-op stubs when prometheus_client is missing)
# ---------------------------------------------------------------------------

if _PROMETHEUS_AVAILABLE:

    http_requests_total = Counter(
        "hireco_http_requests_total",
        "Total HTTP requests",
        ["method", "endpoint", "status"],
    )

    http_request_duration_seconds = Histogram(
        "hireco_http_request_duration_seconds",
        "HTTP request duration in seconds",
        ["method", "endpoint"],
        buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
    )

    scraper_calls_total = Counter(
        "hireco_scraper_calls_total",
        "Total scraper calls by source and result",
        ["source", "result"],
    )

    scraper_call_duration_seconds = Histogram(
        "hireco_scraper_call_duration_seconds",
        "Scraper call duration by source",
        ["source"],
        buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60),
    )

    jobs_ingested_total = Counter(
        "hireco_jobs_ingested_total",
        "Total jobs ingested by source",
        ["source"],
    )

    db_operations_total = Counter(
        "hireco_db_operations_total",
        "Total database operations by table and operation",
        ["table", "operation"],
    )

    active_users_gauge = Gauge(
        "hireco_active_users",
        "Number of active users",
    )

else:

    class _NoOpMetric:
        """Drop-in replacement that does nothing."""

        def labels(self, *args, **kwargs):
            return self

        def inc(self, *args, **kwargs):
            pass

        def dec(self, *args, **kwargs):
            pass

        def observe(self, *args, **kwargs):
            pass

        def time(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def count_exceptions(self):
            """Decorator stub."""
            def deco(fn):
                return fn

            return deco

    http_requests_total = _NoOpMetric()
    http_request_duration_seconds = _NoOpMetric()
    scraper_calls_total = _NoOpMetric()
    scraper_call_duration_seconds = _NoOpMetric()
    jobs_ingested_total = _NoOpMetric()
    db_operations_total = _NoOpMetric()
    active_users_gauge = _NoOpMetric()


# ---------------------------------------------------------------------------
# Middleware / helper functions
# ---------------------------------------------------------------------------


def setup_metrics(app) -> None:
    """Attach Prometheus middleware and /metrics endpoint to a FastAPI app.

    Adds:
      * Middleware that records request count + duration per endpoint.
      * GET /metrics endpoint returning Prometheus text format.
    """

    from fastapi import Request, Response

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next: Callable):
        if not _PROMETHEUS_AVAILABLE:
            return await call_next(request)

        start = time.perf_counter()
        endpoint = request.url.path or "unknown"
        method = request.method

        try:
            response = await call_next(request)
            status = str(response.status_code)
        except Exception:
            status = "500"
            raise

        duration = time.perf_counter() - start

        http_requests_total.labels(method=method, endpoint=endpoint, status=status).inc()
        http_request_duration_seconds.labels(method=method, endpoint=endpoint).observe(
            duration
        )
        return response

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint():
        """Return Prometheus-formatted metrics."""
        from fastapi import Response as FastAPIResponse

        data = generate_latest()
        return FastAPIResponse(content=data.decode(), media_type=CONTENT_TYPE_LATEST)

    logger.info("Prometheus metrics enabled at /metrics")


def record_scraper_call(source: str, success: bool) -> None:
    """Record a scraper invocation result."""
    result = "success" if success else "failure"
    scraper_calls_total.labels(source=source, result=result).inc()


def record_jobs_ingested(source: str, count: int) -> None:
    """Record the number of jobs ingested from a source."""
    jobs_ingested_total.labels(source=source).inc(count)
