from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JSONResponse:
    components: dict[str, str] = {}
    status_code = 200

    try:
        await request.app.state.repository.ping()
        components["database"] = "ok"
    except Exception:
        components["database"] = "unavailable"
        status_code = 503

    if settings.redis_required_for_readiness:
        try:
            await request.app.state.cache.ping()
            components["redis"] = "ok"
        except Exception:
            components["redis"] = "unavailable"
            status_code = 503

    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if status_code == 200 else "not_ready",
            "components": components,
        },
    )
