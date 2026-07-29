from __future__ import annotations

from typing import Any

import redis.asyncio as redis

from app.config import Settings
from app.observability.middleware import CACHE_FAILURES, CACHE_HITS, CACHE_MISSES


class CatalogCache:
    def __init__(self, client: redis.Redis[str], settings: Settings) -> None:
        self._client = client
        self._settings = settings

    async def ping(self) -> None:
        await self._client.ping()

    def _jitter_ttl(self, base_seconds: int) -> int:
        import random

        return base_seconds + random.randint(0, self._settings.cache_jitter_seconds)

    def product_key(self, product_id: Any) -> str:
        return f"catalog:v1:product:{product_id}"

    def categories_key(self) -> str:
        return "catalog:v1:categories"

    async def get_namespace_version(self, category_slug: str | None) -> int:
        key = f"{self._settings.cache_namespace_version_key}:{category_slug or 'all'}"
        try:
            value = await self._client.get(key)
            return int(value) if value else 0
        except Exception:
            CACHE_FAILURES.labels(operation="get_namespace").inc()
            return 0

    async def bump_namespace_version(self, category_slug: str | None) -> None:
        key = f"{self._settings.cache_namespace_version_key}:{category_slug or 'all'}"
        try:
            await self._client.incr(key)
            await self._client.expire(key, self._settings.cache_namespace_version_ttl_seconds)
        except Exception:
            CACHE_FAILURES.labels(operation="bump_namespace").inc()

    def list_key(
        self,
        *,
        filters: Any,
        sort: Any,
        cursor: str | None,
        namespace_version: int,
    ) -> str:
        from app.catalog.validation import filter_fingerprint

        payload = {
            "category": filters.category_slug,
            "min_price": filters.min_price,
            "max_price": filters.max_price,
            "status": filters.status.value,
            "sort": sort.value,
            "cursor": cursor,
            "ns": namespace_version,
        }
        digest = filter_fingerprint(payload)
        return f"catalog:v1:list:{digest}"

    async def get_json(self, key: str, *, cache_type: str = "generic") -> dict[str, Any] | None:
        try:
            raw = await self._client.get(key)
            if not raw:
                CACHE_MISSES.labels(cache_type=cache_type).inc()
                return None
            CACHE_HITS.labels(cache_type=cache_type).inc()
            import json

            parsed: dict[str, Any] = json.loads(raw)
            return parsed
        except Exception:
            CACHE_FAILURES.labels(operation="get_json").inc()
            return None

    async def set_json(self, key: str, value: dict[str, Any], *, ttl_seconds: int) -> None:
        try:
            import json

            await self._client.setex(key, self._jitter_ttl(ttl_seconds), json.dumps(value))
        except Exception:
            CACHE_FAILURES.labels(operation="set_json").inc()

    async def delete_product(self, product_id: Any) -> None:
        try:
            await self._client.delete(self.product_key(product_id))
        except Exception:
            CACHE_FAILURES.labels(operation="delete_product").inc()

    async def acquire_lock(self, key: str) -> bool:
        try:
            return bool(
                await self._client.set(
                    f"lock:{key}",
                    "1",
                    nx=True,
                    ex=self._settings.cache_lock_seconds,
                )
            )
        except Exception:
            CACHE_FAILURES.labels(operation="acquire_lock").inc()
            import structlog

            structlog.get_logger().warning(
                "cache_lock_unavailable",
                key=key,
                message="Redis lock unavailable; continuing without stampede protection",
            )
            return True

    async def release_lock(self, key: str) -> None:
        try:
            await self._client.delete(f"lock:{key}")
        except Exception:
            CACHE_FAILURES.labels(operation="release_lock").inc()

    async def wait_for_json(
        self, key: str, *, cache_type: str, attempts: int = 10, delay_seconds: float = 0.05
    ) -> dict[str, Any] | None:
        for _ in range(attempts):
            cached = await self.get_json(key, cache_type=cache_type)
            if cached:
                return cached
            await self._async_sleep(delay_seconds)
        return None

    async def _async_sleep(self, seconds: float) -> None:
        import asyncio

        await asyncio.sleep(seconds)

    async def delete_categories(self) -> None:
        try:
            await self._client.delete(self.categories_key())
        except Exception:
            CACHE_FAILURES.labels(operation="delete_categories").inc()

    def product_ttl(self) -> int:
        return self._settings.cache_product_ttl_seconds

    def list_ttl(self, *, has_cursor: bool) -> int:
        if has_cursor:
            return self._settings.cache_list_deep_page_ttl_seconds
        return self._settings.cache_list_first_page_ttl_seconds

    def categories_ttl(self) -> int:
        return self._settings.cache_categories_ttl_seconds
