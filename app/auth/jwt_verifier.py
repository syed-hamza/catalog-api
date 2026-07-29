from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, cast

import httpx
from jose import JWTError, jwk, jwt

from app.config import Settings


class JWTVerificationError(Exception):
    pass


@dataclass
class VerifiedClaims:
    subject: str
    scopes: set[str]
    roles: set[str]


class JWTVerifier:
    def __init__(self, settings: Settings) -> None:
        self._issuer = settings.jwt_issuer
        self._audience = settings.jwt_audience
        self._jwks_url = settings.jwt_jwks_url
        self._algorithms = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"]
        self._jwks: dict[str, Any] | None = None
        self._jwks_fetched_at = 0.0
        self._jwks_ttl_seconds = 300.0

    async def _fetch_jwks(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._jwks and (now - self._jwks_fetched_at) < self._jwks_ttl_seconds:
            return self._jwks
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(self._jwks_url)
            response.raise_for_status()
            self._jwks = response.json()
            self._jwks_fetched_at = now
            return self._jwks

    def _find_key(self, jwks: dict[str, Any], kid: str | None) -> dict[str, Any] | None:
        keys = cast(list[dict[str, Any]], jwks.get("keys", []))
        if not keys:
            return None
        if kid:
            for key in keys:
                if key.get("kid") == kid:
                    return key
            return None
        if len(keys) == 1:
            return keys[0]
        raise JWTVerificationError("kid required when multiple JWKS keys are published")

    async def verify(self, token: str) -> VerifiedClaims:
        try:
            header = jwt.get_unverified_header(token)
        except JWTError as exc:
            raise JWTVerificationError("invalid token header") from exc

        jwks = await self._fetch_jwks()
        key_data = self._find_key(jwks, header.get("kid"))
        if not key_data:
            jwks = await self._fetch_jwks(force=True)
            key_data = self._find_key(jwks, header.get("kid"))
        if not key_data:
            raise JWTVerificationError("signing key not found")

        try:
            public_key = jwk.construct(key_data)
            claims = jwt.decode(
                token,
                public_key,
                algorithms=self._algorithms,
                audience=self._audience or None,
                issuer=self._issuer or None,
                options={
                    "verify_aud": bool(self._audience),
                    "verify_iss": bool(self._issuer),
                },
            )
        except JWTError as exc:
            raise JWTVerificationError("token verification failed") from exc

        scope_claim = claims.get("scope", claims.get("scp", ""))
        if isinstance(scope_claim, list):
            scopes = {str(item) for item in scope_claim}
        else:
            scopes = {part for part in str(scope_claim).split() if part}
        roles = {str(role) for role in claims.get("roles", [])}
        return VerifiedClaims(
            subject=str(claims.get("sub", "unknown")),
            scopes=scopes,
            roles=roles,
        )
