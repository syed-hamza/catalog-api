from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class ProductStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class SortMode(StrEnum):
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    UPDATED_DESC = "updated_desc"


class InvalidStateTransitionError(ValueError):
    pass


ALLOWED_TRANSITIONS: dict[ProductStatus, set[ProductStatus]] = {
    ProductStatus.DRAFT: {ProductStatus.ACTIVE, ProductStatus.ARCHIVED},
    ProductStatus.ACTIVE: {ProductStatus.ARCHIVED},
    ProductStatus.ARCHIVED: set(),
}

MAX_NAME_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 5000
MAX_ATTRIBUTES_BYTES = 4096
SKU_PATTERN = r"^[A-Z0-9][A-Z0-9\-]{2,63}$"


@dataclass(frozen=True)
class Category:
    id: UUID
    slug: str
    name: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Product:
    id: UUID
    sku: str
    name: str
    description: str | None
    category_id: UUID
    category_slug: str
    price_cents: int
    currency: str
    attributes: dict[str, Any]
    status: ProductStatus
    version: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


@dataclass(frozen=True)
class ProductFilters:
    category_slug: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    status: ProductStatus = ProductStatus.ACTIVE


@dataclass(frozen=True)
class ListProductsQuery:
    filters: ProductFilters
    sort: SortMode
    limit: int
    cursor: str | None = None


def normalize_sku(sku: str) -> str:
    return sku.strip().upper()


def validate_state_transition(current: ProductStatus, target: ProductStatus) -> None:
    if current == target:
        return
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStateTransitionError(f"invalid status transition from {current} to {target}")


def product_etag(version: int) -> str:
    return f'W/"{version}"'
