from __future__ import annotations

from app.config import Settings

DEFAULT_CURSOR_SECRET = "change-me-in-production-cursor-secret"
DEFAULT_DEV_ADMIN_TOKEN = "dev-admin-token"


def validate_startup_settings(settings: Settings) -> None:
    if settings.environment == "development":
        return

    if settings.dev_auth_bypass:
        raise RuntimeError("DEV_AUTH_BYPASS must be disabled outside development")
    if settings.dev_admin_token == DEFAULT_DEV_ADMIN_TOKEN:
        raise RuntimeError("DEV_ADMIN_TOKEN must be changed outside development")
    if settings.cursor_secret == DEFAULT_CURSOR_SECRET:
        raise RuntimeError("CURSOR_SECRET must be changed outside development")
    if not settings.jwt_enabled:
        raise RuntimeError("JWT_ENABLED must be true outside development")

    missing = [
        name
        for name, value in {
            "JWT_ISSUER": settings.jwt_issuer,
            "JWT_AUDIENCE": settings.jwt_audience,
            "JWT_JWKS_URL": settings.jwt_jwks_url,
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required JWT settings: {', '.join(missing)}")

    cors_origins = [
        origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()
    ]
    if "*" in cors_origins:
        raise RuntimeError("CORS_ORIGINS must not include '*' outside development")

    if settings.metrics_enabled and not settings.metrics_allowed_ip_set:
        raise RuntimeError(
            "METRICS_ALLOWED_IPS must be set when metrics are enabled outside development"
        )
