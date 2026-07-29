from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.catalog.models import (
    MAX_ATTRIBUTES_BYTES,
    MAX_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH,
    SKU_PATTERN,
)
from app.config import Settings

SKU_RE = re.compile(SKU_PATTERN)


class ValidationError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def validate_name(name: str) -> str:
    trimmed = name.strip()
    if not trimmed:
        raise ValidationError("name", "name is required")
    if len(trimmed) > MAX_NAME_LENGTH:
        raise ValidationError("name", f"name must be at most {MAX_NAME_LENGTH} characters")
    return trimmed


def validate_description(description: str | None) -> str | None:
    if description is None:
        return None
    trimmed = description.strip()
    if len(trimmed) > MAX_DESCRIPTION_LENGTH:
        raise ValidationError(
            "description",
            f"description must be at most {MAX_DESCRIPTION_LENGTH} characters",
        )
    return trimmed or None


def validate_sku(sku: str) -> str:
    normalized = sku.strip().upper()
    if not SKU_RE.match(normalized):
        raise ValidationError("sku", "sku must match pattern A-Z0-9 and hyphens, 3-64 chars")
    return normalized


def validate_price(price_cents: int) -> int:
    if price_cents < 0:
        raise ValidationError("price_cents", "price_cents must be non-negative")
    if price_cents > 9_999_999_999:
        raise ValidationError("price_cents", "price_cents exceeds allowed maximum")
    return price_cents


def validate_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(attributes, separators=(",", ":"), sort_keys=True).encode()
    if len(encoded) > MAX_ATTRIBUTES_BYTES:
        raise ValidationError("attributes", f"attributes exceeds {MAX_ATTRIBUTES_BYTES} bytes")
    return attributes


def validate_price_range(min_price: int | None, max_price: int | None) -> None:
    if min_price is not None and min_price < 0:
        raise ValidationError("min_price", "min_price must be non-negative")
    if max_price is not None and max_price < 0:
        raise ValidationError("max_price", "max_price must be non-negative")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise ValidationError("min_price", "min_price cannot be greater than max_price")


def filter_fingerprint(filters: dict[str, Any]) -> str:
    payload = json.dumps(filters, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


class CursorCodec:
    def __init__(self, settings: Settings) -> None:
        self._secret = settings.cursor_secret.encode()
        self._ttl = settings.cursor_ttl_seconds

    def encode(
        self,
        *,
        sort_value: str,
        product_id: UUID,
        sort_mode: str,
        fingerprint: str,
    ) -> str:
        payload = {
            "sv": sort_value,
            "id": str(product_id),
            "sm": sort_mode,
            "fp": fingerprint,
            "exp": int((datetime.now(UTC) + timedelta(seconds=self._ttl)).timestamp()),
        }
        body = base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode()
        ).decode()
        signature = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{signature}"

    def decode(
        self, cursor: str, *, fingerprint: str, sort_mode: str
    ) -> tuple[int | datetime, UUID]:
        try:
            body, signature = cursor.rsplit(".", 1)
            expected = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValidationError("cursor", "invalid cursor signature")
            payload = json.loads(base64.urlsafe_b64decode(body.encode()).decode())
            if payload.get("fp") != fingerprint:
                raise ValidationError("cursor", "cursor does not match current filters")
            if payload.get("sm") != sort_mode:
                raise ValidationError("cursor", "cursor does not match current sort")
            if int(payload.get("exp", 0)) < int(datetime.now(UTC).timestamp()):
                raise ValidationError("cursor", "cursor has expired")
            sort_value = payload["sv"]
            if sort_mode in {"price_asc", "price_desc"}:
                if not isinstance(sort_value, str) or not sort_value.isdecimal():
                    raise ValidationError("cursor", "invalid price cursor")
                typed_sort_value: int | datetime = int(sort_value)
            else:
                if not isinstance(sort_value, str):
                    raise ValidationError("cursor", "invalid timestamp cursor")
                typed_sort_value = datetime.fromisoformat(sort_value)
                if typed_sort_value.tzinfo is None:
                    raise ValidationError("cursor", "invalid timestamp cursor")
            return typed_sort_value, UUID(payload["id"])
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError("cursor", "invalid cursor") from exc
