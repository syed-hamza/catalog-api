from __future__ import annotations

from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse

from app.api.schemas import (
    ProductCreateRequest,
    ProductListResponse,
    ProductResponse,
    ProductUpdateRequest,
)
from app.auth.dependencies import get_optional_principal, require_principal
from app.catalog.models import SortMode, product_etag
from app.catalog.service import CatalogService, Principal, product_to_dict
from app.catalog.validation import ValidationError

router = APIRouter(tags=["products"])


def should_bypass_cache(cache_control: str | None) -> bool:
    if not cache_control:
        return False
    directives = {directive.strip().lower() for directive in cache_control.split(",")}
    return "no-cache" in directives or "no-store" in directives


def get_service(request: Request) -> CatalogService:
    return cast(CatalogService, request.app.state.catalog_service)


@router.post("/products", response_model=ProductResponse, status_code=201)
async def create_product(
    payload: ProductCreateRequest,
    service: Annotated[CatalogService, Depends(get_service)],
    principal: Annotated[Principal, Depends(require_principal)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    product = await service.create_product(
        payload.model_dump(),
        principal=principal,
        idempotency_key=idempotency_key,
    )
    body = product_to_dict(product)
    return JSONResponse(
        status_code=201,
        content=body,
        headers={"ETag": product_etag(product.version)},
    )


@router.get("/products/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: UUID,
    request: Request,
    service: Annotated[CatalogService, Depends(get_service)],
    principal: Annotated[Principal | None, Depends(get_optional_principal)],
    cache_control: Annotated[str | None, Header(alias="Cache-Control")] = None,
) -> Response:
    bypass_cache = should_bypass_cache(cache_control)
    product = await service.get_product(
        product_id,
        principal=principal,
        use_follower_read=True,
        bypass_cache=bypass_cache,
    )
    body = product_to_dict(product)
    return JSONResponse(content=body, headers={"ETag": product_etag(product.version)})


@router.get("/products", response_model=ProductListResponse)
async def list_products(
    service: Annotated[CatalogService, Depends(get_service)],
    category: Annotated[str | None, Query()] = None,
    min_price: Annotated[int | None, Query(ge=0)] = None,
    max_price: Annotated[int | None, Query(ge=0)] = None,
    sort: Annotated[str, Query()] = "updated_desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query()] = None,
    cache_control: Annotated[str | None, Header(alias="Cache-Control")] = None,
) -> dict[str, Any]:
    try:
        sort_mode = SortMode(sort)
    except ValueError as exc:
        raise ValidationError("sort", "unsupported sort value") from exc

    return await service.list_products(
        category=category,
        min_price=min_price,
        max_price=max_price,
        sort=sort_mode,
        limit=limit,
        cursor=cursor,
        use_follower_read=True,
        bypass_cache=should_bypass_cache(cache_control),
    )


@router.patch("/products/{product_id}", response_model=ProductResponse)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    service: Annotated[CatalogService, Depends(get_service)],
    principal: Annotated[Principal, Depends(require_principal)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> Response:
    product = await service.update_product(
        product_id,
        payload.model_dump(exclude_unset=True),
        principal=principal,
        if_match=if_match,
    )
    body = product_to_dict(product)
    return JSONResponse(content=body, headers={"ETag": product_etag(product.version)})


@router.delete("/products/{product_id}", status_code=204)
async def delete_product(
    product_id: UUID,
    service: Annotated[CatalogService, Depends(get_service)],
    principal: Annotated[Principal, Depends(require_principal)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> Response:
    await service.delete_product(product_id, principal=principal, if_match=if_match)
    return Response(status_code=204)
