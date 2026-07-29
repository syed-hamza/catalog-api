from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.catalog.models import InvalidStateTransitionError
from app.catalog.service import ForbiddenError, NotFoundError
from app.catalog.validation import ValidationError
from app.repositories.cockroach import ConflictError, DuplicateSKUError, IdempotencyMismatchError


class ProblemDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str | None = None
    error_code: str
    errors: list[dict[str, str]] = Field(default_factory=list)


def problem_response(
    *,
    status: int,
    title: str,
    detail: str,
    error_code: str,
    request: Request,
    errors: list[dict[str, str]] | None = None,
) -> JSONResponse:
    body = ProblemDetail(
        title=title,
        status=status,
        detail=detail,
        error_code=error_code,
        instance=str(request.url),
        errors=errors or [],
    )
    return JSONResponse(
        status_code=status, content=body.model_dump(), media_type="application/problem+json"
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ValidationError)
    async def validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
        return problem_response(
            status=400,
            title="Validation Error",
            detail=exc.message,
            error_code="validation_error",
            request=request,
            errors=[{"field": exc.field, "message": exc.message}],
        )

    @app.exception_handler(InvalidStateTransitionError)
    async def transition_handler(
        request: Request, exc: InvalidStateTransitionError
    ) -> JSONResponse:
        return problem_response(
            status=400,
            title="Validation Error",
            detail=str(exc),
            error_code="invalid_state_transition",
            request=request,
        )

    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
        return problem_response(
            status=404,
            title="Not Found",
            detail=str(exc),
            error_code="not_found",
            request=request,
        )

    @app.exception_handler(ForbiddenError)
    async def forbidden_handler(request: Request, exc: ForbiddenError) -> JSONResponse:
        return problem_response(
            status=403,
            title="Forbidden",
            detail=str(exc),
            error_code="forbidden",
            request=request,
        )

    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
        return problem_response(
            status=409,
            title="Conflict",
            detail=str(exc),
            error_code="conflict",
            request=request,
        )

    @app.exception_handler(DuplicateSKUError)
    async def duplicate_sku_handler(request: Request, exc: DuplicateSKUError) -> JSONResponse:
        return problem_response(
            status=409,
            title="Conflict",
            detail=str(exc),
            error_code="duplicate_sku",
            request=request,
        )

    @app.exception_handler(IdempotencyMismatchError)
    async def idempotency_mismatch_handler(
        request: Request, exc: IdempotencyMismatchError
    ) -> JSONResponse:
        return problem_response(
            status=409,
            title="Conflict",
            detail=str(exc),
            error_code="idempotency_mismatch",
            request=request,
        )

    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {"field": ".".join(str(part) for part in error.get("loc", [])), "message": error["msg"]}
            for error in exc.errors()
        ]
        return problem_response(
            status=422,
            title="Validation Error",
            detail="request validation failed",
            error_code="request_validation_error",
            request=request,
            errors=errors,
        )
