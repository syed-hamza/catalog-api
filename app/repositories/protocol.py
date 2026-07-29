from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from app.catalog.models import Category, ListProductsQuery, Product, ProductStatus


class CatalogRepository(Protocol):
    async def ping(self) -> None: ...

    async def list_categories(self, *, use_follower_read: bool) -> list[Category]: ...

    async def get_category_by_slug(self, slug: str) -> Category | None: ...

    async def category_exists(self, category_id: UUID) -> bool: ...

    async def create_product(
        self,
        *,
        sku: str,
        name: str,
        description: str | None,
        category_id: UUID,
        price_cents: int,
        currency: str,
        attributes: dict[str, Any],
        status: ProductStatus,
        idempotency_key: str | None,
        request_hash: str | None = None,
        subject: str | None = None,
    ) -> Product: ...

    async def get_product_by_id(
        self,
        product_id: UUID,
        *,
        include_non_active: bool,
        use_follower_read: bool,
    ) -> Product | None: ...

    async def list_products(
        self,
        query: ListProductsQuery,
        *,
        use_follower_read: bool,
    ) -> list[Product]: ...

    async def update_product(
        self,
        product_id: UUID,
        *,
        expected_version: int,
        name: str | None,
        description: str | None,
        description_set: bool,
        category_id: UUID | None,
        price_cents: int | None,
        attributes: dict[str, Any] | None,
        status: ProductStatus | None,
    ) -> Product: ...

    async def soft_delete_product(self, product_id: UUID, *, expected_version: int) -> None: ...

    async def get_idempotent_product_id(self, key: str) -> UUID | None: ...
