from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.cache.redis_cache import CatalogCache
from app.catalog.models import (
    ListProductsQuery,
    Product,
    ProductFilters,
    ProductStatus,
    SortMode,
    validate_state_transition,
)
from app.catalog.validation import (
    CursorCodec,
    ValidationError,
    filter_fingerprint,
    validate_attributes,
    validate_description,
    validate_name,
    validate_price,
    validate_price_range,
    validate_sku,
)
from app.observability.middleware import PRODUCT_WRITES
from app.repositories.cockroach import ConflictError, IdempotencyMismatchError
from app.repositories.protocol import CatalogRepository


class NotFoundError(Exception):
    pass


class ForbiddenError(Exception):
    pass


@dataclass
class Principal:
    subject: str
    scopes: set[str]
    roles: set[str]

    def can_write(self) -> bool:
        return bool(self.scopes.intersection({"catalog:write", "catalog:admin"}))


def idempotency_request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def product_to_dict(product: Product) -> dict[str, Any]:
    return {
        "id": str(product.id),
        "sku": product.sku,
        "name": product.name,
        "description": product.description,
        "category_id": str(product.category_id),
        "category_slug": product.category_slug,
        "price_cents": product.price_cents,
        "currency": product.currency,
        "attributes": product.attributes,
        "status": product.status.value,
        "version": product.version,
        "created_at": product.created_at.isoformat(),
        "updated_at": product.updated_at.isoformat(),
    }


class CatalogService:
    def __init__(
        self,
        repository: CatalogRepository,
        cache: CatalogCache,
        cursor_codec: CursorCodec,
    ) -> None:
        self._repository = repository
        self._cache = cache
        self._cursor_codec = cursor_codec

    async def list_categories(self, *, use_follower_read: bool = True) -> list[dict[str, Any]]:
        cache_key = self._cache.categories_key()
        cached = await self._cache.get_json(cache_key, cache_type="categories")
        if cached:
            return list(cached["items"])

        categories = await self._repository.list_categories(use_follower_read=use_follower_read)
        items = [
            {
                "id": str(category.id),
                "slug": category.slug,
                "name": category.name,
                "created_at": category.created_at.isoformat(),
                "updated_at": category.updated_at.isoformat(),
            }
            for category in categories
        ]
        await self._cache.set_json(
            cache_key,
            {"items": items},
            ttl_seconds=self._cache.categories_ttl(),
        )
        return items

    async def create_product(
        self,
        payload: dict[str, Any],
        *,
        principal: Principal,
        idempotency_key: str | None,
    ) -> Product:
        if not principal.can_write():
            raise ForbiddenError("missing catalog write scope")

        request_hash = idempotency_request_hash(payload) if idempotency_key else None

        if idempotency_key:
            existing_id = await self._repository.get_idempotent_product_id(idempotency_key)
            if existing_id:
                product = await self._repository.get_product_by_id(
                    existing_id,
                    include_non_active=True,
                    use_follower_read=False,
                )
                if product:
                    PRODUCT_WRITES.labels(operation="create", outcome="idempotent_replay").inc()
                    return product

        category_slug = payload["category_slug"]
        category = await self._repository.get_category_by_slug(category_slug)
        if not category:
            raise ValidationError("category_slug", "unknown category")

        try:
            product = await self._repository.create_product(
                sku=validate_sku(payload["sku"]),
                name=validate_name(payload["name"]),
                description=validate_description(payload.get("description")),
                category_id=category.id,
                price_cents=validate_price(int(payload["price_cents"])),
                currency="USD",
                attributes=validate_attributes(payload.get("attributes", {})),
                status=ProductStatus(payload.get("status", ProductStatus.DRAFT.value)),
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                subject=principal.subject,
            )
        except IdempotencyMismatchError:
            PRODUCT_WRITES.labels(operation="create", outcome="idempotency_mismatch").inc()
            raise
        PRODUCT_WRITES.labels(operation="create", outcome="success").inc()
        await self._invalidate_product(product)
        return product

    async def get_product(
        self,
        product_id: UUID,
        *,
        principal: Principal | None,
        use_follower_read: bool,
        bypass_cache: bool,
    ) -> Product:
        include_non_active = bool(principal and principal.can_write())
        cache_key = self._cache.product_key(product_id)
        lock_acquired = False
        if not bypass_cache and not include_non_active:
            cached = await self._cache.get_json(cache_key, cache_type="product")
            if cached:
                return self._product_from_dict(cached)
            lock_acquired = await self._cache.acquire_lock(cache_key)
            if not lock_acquired:
                cached = await self._cache.wait_for_json(cache_key, cache_type="product")
                if cached:
                    return self._product_from_dict(cached)
            else:
                cached = await self._cache.get_json(cache_key, cache_type="product")
                if cached:
                    await self._cache.release_lock(cache_key)
                    return self._product_from_dict(cached)

        product = await self._repository.get_product_by_id(
            product_id,
            include_non_active=include_non_active,
            use_follower_read=use_follower_read and not bypass_cache,
        )
        if not product:
            raise NotFoundError("product not found")
        if not include_non_active and product.status != ProductStatus.ACTIVE:
            raise NotFoundError("product not found")

        if not include_non_active:
            await self._cache.set_json(
                cache_key,
                product_to_dict(product),
                ttl_seconds=self._cache.product_ttl(),
            )
            if lock_acquired:
                await self._cache.release_lock(cache_key)
        return product

    async def list_products(
        self,
        *,
        category: str | None,
        min_price: int | None,
        max_price: int | None,
        sort: SortMode,
        limit: int,
        cursor: str | None,
        use_follower_read: bool,
        bypass_cache: bool,
    ) -> dict[str, Any]:
        validate_price_range(min_price, max_price)
        filters = ProductFilters(
            category_slug=category,
            min_price=min_price,
            max_price=max_price,
            status=ProductStatus.ACTIVE,
        )
        query = ListProductsQuery(filters=filters, sort=sort, limit=limit, cursor=cursor)

        namespace_version = await self._cache.get_namespace_version(category)
        cache_key = self._cache.list_key(
            filters=filters,
            sort=sort,
            cursor=cursor,
            namespace_version=namespace_version,
        )
        lock_acquired = False
        if not bypass_cache:
            cached = await self._cache.get_json(cache_key, cache_type="list")
            if cached:
                return cached
            lock_acquired = await self._cache.acquire_lock(cache_key)
            if not lock_acquired:
                cached = await self._cache.wait_for_json(cache_key, cache_type="list")
                if cached:
                    return cached
            else:
                cached = await self._cache.get_json(cache_key, cache_type="list")
                if cached:
                    await self._cache.release_lock(cache_key)
                    return cached

        products = await self._repository.list_products(
            query, use_follower_read=use_follower_read and not bypass_cache
        )
        has_more = len(products) > limit
        page = products[:limit]

        next_cursor = None
        if has_more:
            last = page[-1]
            fingerprint = filter_fingerprint(
                {
                    "category": filters.category_slug,
                    "min_price": filters.min_price,
                    "max_price": filters.max_price,
                    "status": filters.status.value,
                }
            )
            if sort == SortMode.PRICE_ASC:
                sort_value = str(last.price_cents)
            elif sort == SortMode.PRICE_DESC:
                sort_value = str(last.price_cents)
            else:
                sort_value = last.updated_at.isoformat()
            next_cursor = self._cursor_codec.encode(
                sort_value=sort_value,
                product_id=last.id,
                sort_mode=sort.value,
                fingerprint=fingerprint,
            )

        response = {
            "items": [product_to_dict(product) for product in page],
            "filters": {
                "category": category,
                "min_price": min_price,
                "max_price": max_price,
                "sort": sort.value,
                "limit": limit,
            },
        }
        if next_cursor:
            response["next_cursor"] = next_cursor

        await self._cache.set_json(
            cache_key,
            response,
            ttl_seconds=self._cache.list_ttl(has_cursor=bool(cursor)),
        )
        if lock_acquired:
            await self._cache.release_lock(cache_key)
        return response

    async def update_product(
        self,
        product_id: UUID,
        payload: dict[str, Any],
        *,
        principal: Principal,
        if_match: str | None,
    ) -> Product:
        if not principal.can_write():
            raise ForbiddenError("missing catalog write scope")
        if not if_match:
            raise ValidationError("If-Match", "If-Match header is required")
        if not payload:
            raise ValidationError("body", "at least one field must be provided")

        current = await self._repository.get_product_by_id(
            product_id,
            include_non_active=True,
            use_follower_read=False,
        )
        if not current:
            raise NotFoundError("product not found")

        expected_version = self._parse_if_match(if_match)
        if expected_version != current.version:
            raise ConflictError("stale version")

        status = ProductStatus(payload["status"]) if "status" in payload else None
        if status:
            validate_state_transition(current.status, status)

        category_id = None
        if "category_slug" in payload:
            category = await self._repository.get_category_by_slug(payload["category_slug"])
            if not category:
                raise ValidationError("category_slug", "unknown category")
            category_id = category.id

        try:
            updated = await self._repository.update_product(
                product_id,
                expected_version=expected_version,
                name=validate_name(payload["name"]) if "name" in payload else None,
                description=validate_description(payload["description"])
                if "description" in payload
                else None,
                description_set="description" in payload,
                category_id=category_id,
                price_cents=validate_price(int(payload["price_cents"]))
                if "price_cents" in payload
                else None,
                attributes=validate_attributes(payload["attributes"])
                if "attributes" in payload
                else None,
                status=status,
            )
        except ConflictError:
            raise ConflictError("stale version") from None

        PRODUCT_WRITES.labels(operation="update", outcome="success").inc()
        await self._invalidate_product(updated, previous_category_slug=current.category_slug)
        return updated

    async def delete_product(
        self,
        product_id: UUID,
        *,
        principal: Principal,
        if_match: str | None,
    ) -> None:
        if not principal.can_write():
            raise ForbiddenError("missing catalog write scope")
        if not if_match:
            raise ValidationError("If-Match", "If-Match header is required")

        current = await self._repository.get_product_by_id(
            product_id,
            include_non_active=True,
            use_follower_read=False,
        )
        if not current:
            raise NotFoundError("product not found")

        expected_version = self._parse_if_match(if_match)
        try:
            await self._repository.soft_delete_product(
                product_id, expected_version=expected_version
            )
        except ConflictError:
            raise ConflictError("stale version") from None
        PRODUCT_WRITES.labels(operation="delete", outcome="success").inc()
        await self._invalidate_product(current)

    async def _invalidate_product(
        self,
        product: Product,
        *,
        previous_category_slug: str | None = None,
    ) -> None:
        await self._cache.delete_product(product.id)
        await self._cache.bump_namespace_version(product.category_slug)
        await self._cache.bump_namespace_version(None)
        await self._cache.delete_categories()
        if previous_category_slug and previous_category_slug != product.category_slug:
            await self._cache.bump_namespace_version(previous_category_slug)

    def _parse_if_match(self, header: str) -> int:
        cleaned = header.strip().removeprefix("W/").strip('"')
        try:
            return int(cleaned)
        except ValueError as exc:
            raise ValidationError("If-Match", "invalid If-Match header") from exc

    def _product_from_dict(self, data: dict[str, Any]) -> Product:
        return Product(
            id=UUID(data["id"]),
            sku=data["sku"],
            name=data["name"],
            description=data.get("description"),
            category_id=UUID(data["category_id"]),
            category_slug=data["category_slug"],
            price_cents=int(data["price_cents"]),
            currency=data["currency"],
            attributes=data.get("attributes", {}),
            status=ProductStatus(data["status"]),
            version=int(data["version"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            deleted_at=None,
        )
