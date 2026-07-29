from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from fastapi import Request, Response
from prometheus_client import Counter, Histogram, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import PlainTextResponse

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["route", "method", "status"],
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration",
    ["route", "method"],
)
DB_QUERY_DURATION = Histogram(
    "catalog_db_query_duration_seconds",
    "Database query duration",
    ["operation"],
)
CACHE_HITS = Counter("catalog_cache_hits_total", "Cache hits", ["cache_type"])
CACHE_MISSES = Counter("catalog_cache_misses_total", "Cache misses", ["cache_type"])
CACHE_FAILURES = Counter("catalog_cache_failures_total", "Cache failures", ["operation"])
PRODUCT_WRITES = Counter("catalog_products_write_total", "Product writes", ["operation", "outcome"])
AUTH_DENIALS = Counter("catalog_auth_denials_total", "Auth denials", ["reason"])


def configure_logging(level: str) -> None:
    import logging

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
    )


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    if route is not None and getattr(route, "path", None):
        return str(route.path)
    return request.url.path


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        trace_id = request.headers.get("traceparent", request_id)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id, trace_id=trace_id)
        request.state.request_id = request_id
        request.state.trace_id = trace_id

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        route = _route_label(request)
        HTTP_REQUESTS.labels(route=route, method=request.method, status=response.status_code).inc()
        HTTP_DURATION.labels(route=route, method=request.method).observe(duration_ms / 1000)

        response.headers["X-Request-ID"] = request_id
        structlog.get_logger().info(
            "request_completed",
            route=route,
            method=request.method,
            status_code=response.status_code,
            latency_ms=round(duration_ms, 2),
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any) -> None:
        super().__init__(app)

    def _is_write(self, request: Request) -> bool:
        return request.method in {"POST", "PATCH", "PUT", "DELETE"}

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path in {"/healthz", "/readyz", "/metrics"}:
            return await call_next(request)

        limiter = getattr(request.app.state, "rate_limiter", None)
        if limiter is not None:
            allowed = await limiter.allow(request=request, is_write=self._is_write(request))
            if not allowed:
                AUTH_DENIALS.labels(reason="rate_limit").inc()
                return PlainTextResponse("rate limit exceeded", status_code=429)

        return await call_next(request)


def metrics_endpoint(request: Request) -> PlainTextResponse:
    settings = getattr(request.app.state, "settings", None)
    if settings is not None and not settings.metrics_enabled:
        return PlainTextResponse("metrics disabled", status_code=404)

    if settings is not None and settings.metrics_allowed_ip_set:
        client = request.client
        remote = client.host if client else "unknown"
        if remote not in settings.metrics_allowed_ip_set:
            return PlainTextResponse("forbidden", status_code=403)

    return PlainTextResponse(generate_latest().decode(), media_type="text/plain; version=0.0.4")
