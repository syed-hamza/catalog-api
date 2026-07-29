from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request

from app.api.schemas import CategoryResponse
from app.catalog.service import CatalogService

router = APIRouter(tags=["categories"])


def get_service(request: Request) -> CatalogService:
    return cast(CatalogService, request.app.state.catalog_service)


@router.get("/categories", response_model=list[CategoryResponse])
async def list_categories(
    service: Annotated[CatalogService, Depends(get_service)],
) -> list[dict[str, str]]:
    return await service.list_categories(use_follower_read=True)
