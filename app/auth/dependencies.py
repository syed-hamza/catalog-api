from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.auth.jwt_verifier import JWTVerificationError, JWTVerifier
from app.catalog.service import Principal
from app.config import Settings, get_settings


@dataclass
class AuthSettings:
    enabled: bool
    issuer: str
    audience: str
    jwks_url: str
    dev_bypass: bool
    dev_admin_token: str
    required_scopes: set[str]
    environment: str


def build_auth_settings(settings: Settings) -> AuthSettings:
    return AuthSettings(
        enabled=settings.jwt_enabled,
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        jwks_url=settings.jwt_jwks_url,
        dev_bypass=settings.dev_auth_bypass and settings.environment == "development",
        dev_admin_token=settings.dev_admin_token,
        required_scopes={scope.strip() for scope in settings.jwt_required_scopes_write.split(",")},
        environment=settings.environment,
    )


def _principal_from_claims(subject: str, scopes: set[str], roles: set[str]) -> Principal:
    return Principal(subject=subject, scopes=scopes, roles=roles)


async def get_optional_principal(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Principal | None:
    auth = build_auth_settings(settings)
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header.removeprefix("Bearer ").strip()
    if auth.dev_bypass and token == auth.dev_admin_token:
        return _principal_from_claims("dev-admin", {"catalog:admin"}, {"admin"})
    if not auth.enabled:
        return None

    verifier: JWTVerifier | None = getattr(request.app.state, "jwt_verifier", None)
    if verifier is None:
        raise HTTPException(status_code=503, detail="authentication unavailable")
    try:
        claims = await verifier.verify(token)
    except JWTVerificationError as exc:
        raise HTTPException(status_code=401, detail="invalid token") from exc
    return _principal_from_claims(claims.subject, claims.scopes, claims.roles)


async def require_principal(
    principal: Annotated[Principal | None, Depends(get_optional_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Principal:
    if principal is None:
        raise HTTPException(status_code=401, detail="authentication required")
    auth = build_auth_settings(settings)
    if not principal.scopes.intersection(auth.required_scopes):
        raise HTTPException(status_code=403, detail="missing required scope")
    return principal
