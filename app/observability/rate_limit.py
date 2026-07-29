from __future__ import annotations

import time
from typing import Any, cast

import redis.asyncio as redis

from app.config import Settings


class RedisRateLimiter:
    def __init__(self, client: redis.Redis[str], settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def _client_key(self, request: Any) -> str:
        client = getattr(request, "client", None)
        remote = client.host if client else "unknown"
        if (
            self._settings.trust_forwarded_for
            and remote in self._settings.trusted_proxy_ip_set
        ):
            forwarded = request.headers.get("X-Forwarded-For")
            if forwarded:
                return cast(str, forwarded.split(",")[0].strip())
        return str(remote)

    async def allow(self, *, request: Any, is_write: bool) -> bool:
        limit = (
            self._settings.rate_limit_writes_per_minute
            if is_write
            else self._settings.rate_limit_reads_per_minute
        )
        now = int(time.time())
        window = now // 60
        key = f"ratelimit:{'write' if is_write else 'read'}:{self._client_key(request)}:{window}"
        try:
            count = await self._client.incr(key)
            if count == 1:
                await self._client.expire(key, 120)
            return count <= limit
        except Exception:
            fail_closed = (
                self._settings.environment != "development"
                or self._settings.rate_limit_fail_closed_on_write
            )
            if is_write and fail_closed:
                return False
            if not is_write and self._settings.rate_limit_fail_closed_on_read:
                return False
            return True
