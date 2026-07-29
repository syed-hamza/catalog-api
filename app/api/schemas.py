from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProductCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str
    name: str
    description: str | None = None
    category_slug: str
    price_cents: int = Field(ge=0)
    attributes: dict[str, Any] = Field(default_factory=dict)
    status: Literal["draft", "active", "archived"] = "draft"


class ProductUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    description: str | None = None
    category_slug: str | None = None
    price_cents: int | None = Field(default=None, ge=0)
    attributes: dict[str, Any] | None = None
    status: Literal["draft", "active", "archived"] | None = None


class ProductResponse(BaseModel):
    id: UUID
    sku: str
    name: str
    description: str | None
    category_id: UUID
    category_slug: str
    price_cents: int
    currency: str
    attributes: dict[str, Any]
    status: str
    version: int
    created_at: str
    updated_at: str


class ProductListResponse(BaseModel):
    items: list[ProductResponse]
    next_cursor: str | None = None
    filters: dict[str, Any]


class CategoryResponse(BaseModel):
    id: UUID
    slug: str
    name: str
    created_at: str
    updated_at: str
