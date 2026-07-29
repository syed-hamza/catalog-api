from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
import redis.asyncio as redis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_exception_handlers
from app.api.routes import categories, health, products
from app.auth.jwt_verifier import JWTVerifier
from app.cache.redis_cache import CatalogCache
from app.catalog.service import CatalogService
from app.catalog.validation import CursorCodec
from app.config import get_settings
from app.observability.middleware import (
    RateLimitMiddleware,
    RequestContextMiddleware,
    configure_logging,
    metrics_endpoint,
)
from app.observability.rate_limit import RedisRateLimiter
from app.observability.request_limits import RequestBodyLimitMiddleware, RequestTimeoutMiddleware
from app.repositories.cockroach import CockroachCatalogRepository
from app.startup import validate_startup_settings


def _configure_otel(app: FastAPI, endpoint: str) -> None:
    if not endpoint:
        return
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.asyncpg import AsyncPGInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.redis import RedisInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "catalog-api"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)
    AsyncPGInstrumentor().instrument()  # type: ignore[no-untyped-call]
    RedisInstrumentor().instrument()


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.execute("SET multiple_active_portals_enabled = true")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    validate_startup_settings(settings)
    configure_logging(settings.log_level)

    pool = await asyncpg.create_pool(
        dsn=settings.database_url,
        min_size=settings.database_pool_min,
        max_size=settings.database_pool_max,
        command_timeout=settings.database_query_timeout_seconds,
        init=_init_connection,
    )
    redis_client = redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=settings.redis_timeout_seconds,
    )
    cursor_codec = CursorCodec(settings)
    repository = CockroachCatalogRepository(pool, settings, cursor_codec)
    cache = CatalogCache(redis_client, settings)
    service = CatalogService(repository, cache, cursor_codec)
    jwt_verifier = JWTVerifier(settings) if settings.jwt_enabled else None
    rate_limiter = RedisRateLimiter(redis_client, settings)

    app.state.settings = settings
    app.state.pool = pool
    app.state.redis = redis_client
    app.state.repository = repository
    app.state.cache = cache
    app.state.catalog_service = service
    app.state.cursor_codec = cursor_codec
    app.state.jwt_verifier = jwt_verifier
    app.state.rate_limiter = rate_limiter

    yield

    await redis_client.close()
    await pool.close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Product Catalog API",
        version="1.0.0",
        docs_url="/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
    allow_credentials = origins != ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(RequestTimeoutMiddleware, timeout_seconds=settings.request_timeout_seconds)
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    _configure_otel(app, settings.otel_exporter_otlp_endpoint)

    app.include_router(health.router)
    app.include_router(products.router, prefix="/v1")
    app.include_router(categories.router, prefix="/v1")
    app.add_api_route("/metrics", metrics_endpoint, methods=["GET"], include_in_schema=False)
    return app


app = create_app()
