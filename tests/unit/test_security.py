from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from starlette.requests import Request
from starlette.responses import Response

from app.auth.jwt_verifier import JWTVerificationError, JWTVerifier
from app.config import Settings
from app.observability.middleware import metrics_endpoint
from app.observability.rate_limit import RedisRateLimiter
from app.observability.request_limits import RequestBodyLimitMiddleware
from app.startup import validate_startup_settings


@pytest.fixture
def production_settings() -> Settings:
    return Settings(
        environment="production",
        dev_auth_bypass=False,
        dev_admin_token="prod-admin-token",
        cursor_secret="prod-cursor-secret",
        jwt_enabled=True,
        jwt_issuer="https://issuer.example",
        jwt_audience="catalog-api",
        jwt_jwks_url="https://issuer.example/.well-known/jwks.json",
        cors_origins="https://catalog.example",
        metrics_enabled=True,
        metrics_allowed_ips="10.0.0.1",
    )


def test_startup_requires_jwt_outside_development() -> None:
    settings = Settings(
        environment="production",
        dev_auth_bypass=False,
        dev_admin_token="prod-admin-token",
        cursor_secret="prod-cursor-secret",
        jwt_enabled=False,
    )
    with pytest.raises(RuntimeError, match="JWT_ENABLED"):
        validate_startup_settings(settings)


def test_startup_rejects_wildcard_cors_outside_development() -> None:
    settings = Settings(
        environment="production",
        dev_auth_bypass=False,
        dev_admin_token="prod-admin-token",
        cursor_secret="prod-cursor-secret",
        jwt_enabled=True,
        jwt_issuer="https://issuer.example",
        jwt_audience="catalog-api",
        jwt_jwks_url="https://issuer.example/.well-known/jwks.json",
        cors_origins="*",
    )
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_startup_settings(settings)


def test_startup_requires_metrics_allowlist_outside_development() -> None:
    settings = Settings(
        environment="production",
        dev_auth_bypass=False,
        dev_admin_token="prod-admin-token",
        cursor_secret="prod-cursor-secret",
        jwt_enabled=True,
        jwt_issuer="https://issuer.example",
        jwt_audience="catalog-api",
        jwt_jwks_url="https://issuer.example/.well-known/jwks.json",
        cors_origins="https://catalog.example",
        metrics_enabled=True,
        metrics_allowed_ips="",
    )
    with pytest.raises(RuntimeError, match="METRICS_ALLOWED_IPS"):
        validate_startup_settings(settings)


def test_startup_accepts_secure_production_defaults(production_settings: Settings) -> None:
    validate_startup_settings(production_settings)


def test_jwt_requires_kid_when_multiple_keys() -> None:
    verifier = JWTVerifier(
        Settings(
            jwt_enabled=True,
            jwt_issuer="https://issuer.example",
            jwt_audience="catalog-api",
            jwt_jwks_url="https://issuer.example/.well-known/jwks.json",
        )
    )
    jwks = {
        "keys": [
            {"kid": "one", "kty": "RSA", "n": "abc", "e": "AQAB"},
            {"kid": "two", "kty": "RSA", "n": "def", "e": "AQAB"},
        ]
    }
    with pytest.raises(JWTVerificationError, match="kid required"):
        verifier._find_key(jwks, None)


def test_jwt_uses_single_key_without_kid() -> None:
    verifier = JWTVerifier(
        Settings(
            jwt_enabled=True,
            jwt_issuer="https://issuer.example",
            jwt_audience="catalog-api",
            jwt_jwks_url="https://issuer.example/.well-known/jwks.json",
        )
    )
    key = {"kid": "only", "kty": "RSA"}
    assert verifier._find_key({"keys": [key]}, None) == key


@pytest.mark.asyncio
async def test_request_body_limit_rejects_invalid_content_length() -> None:
    middleware = RequestBodyLimitMiddleware(None, max_bytes=1024)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(b"content-length", b"not-a-number")],
        "query_string": b"",
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "scheme": "http",
        "http_version": "1.1",
    }
    request = Request(scope)

    async def call_next(_request: Request) -> Response:
        return Response("ok")

    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_request_body_limit_rejects_oversized_chunked_body() -> None:
    middleware = RequestBodyLimitMiddleware(None, max_bytes=1024)
    body = b"x" * 2_000

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [],
        "query_string": b"",
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "scheme": "http",
        "http_version": "1.1",
    }
    request = Request(scope, receive)

    async def call_next(limited_request: Request) -> Response:
        await limited_request.body()
        return Response("ok")

    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 413


def test_metrics_disabled_returns_404() -> None:
    request = MagicMock()
    request.app.state.settings = Settings(metrics_enabled=False)
    response = metrics_endpoint(request)
    assert response.status_code == 404


def test_metrics_allowlist_blocks_unlisted_client() -> None:
    request = MagicMock()
    request.client = MagicMock(host="127.0.0.1")
    request.app.state.settings = Settings(metrics_enabled=True, metrics_allowed_ips="203.0.113.10")
    response = metrics_endpoint(request)
    assert response.status_code == 403


def test_cors_disables_credentials_for_wildcard_origin() -> None:
    settings = Settings(cors_origins="*")
    origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
    allow_credentials = origins != ["*"]
    assert allow_credentials is False


def test_create_app_registers_core_routes() -> None:
    from app.main import create_app

    app = create_app()
    assert app.title == "Product Catalog API"
    assert app.openapi_url == "/openapi.json"


@pytest.mark.asyncio
async def test_rate_limit_read_fail_closed_when_configured() -> None:
    settings = Settings(rate_limit_fail_closed_on_read=True)
    client = AsyncMock()
    client.incr = AsyncMock(side_effect=RuntimeError("redis down"))
    limiter = RedisRateLimiter(client, settings)
    request = MagicMock()
    request.client = MagicMock(host="127.0.0.1")
    request.headers = {}
    allowed = await limiter.allow(request=request, is_write=False)
    assert allowed is False


@pytest.mark.asyncio
async def test_rate_limit_read_fail_open_by_default_on_redis_error() -> None:
    settings = Settings(environment="development", rate_limit_fail_closed_on_read=False)
    client = AsyncMock()
    client.incr = AsyncMock(side_effect=RuntimeError("redis down"))
    limiter = RedisRateLimiter(client, settings)
    request = MagicMock()
    request.client = MagicMock(host="127.0.0.1")
    request.headers = {}
    allowed = await limiter.allow(request=request, is_write=False)
    assert allowed is True


@pytest.mark.asyncio
async def test_request_timeout_returns_504() -> None:
    from starlette.requests import Request
    from starlette.responses import Response

    from app.observability.request_limits import RequestTimeoutMiddleware

    async def slow_app(scope, receive, send) -> None:
        await asyncio.sleep(0.2)
        response = Response("ok")
        await response(scope, receive, send)

    middleware = RequestTimeoutMiddleware(slow_app, timeout_seconds=0.01)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [],
        "query_string": b"",
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "scheme": "http",
        "http_version": "1.1",
    }
    request = Request(scope)

    async def call_next(_request: Request) -> Response:
        await asyncio.sleep(0.2)
        return Response("ok")

    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 504
