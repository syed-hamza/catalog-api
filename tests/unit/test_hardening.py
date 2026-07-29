import pytest

from app.api.routes.products import should_bypass_cache
from app.catalog.models import InvalidStateTransitionError, ProductStatus, validate_state_transition
from app.catalog.service import idempotency_request_hash
from app.catalog.validation import CursorCodec, ValidationError, filter_fingerprint
from app.config import Settings
from app.startup import validate_startup_settings


@pytest.fixture
def codec() -> CursorCodec:
    return CursorCodec(Settings(cursor_secret="test-secret"))


def test_cursor_round_trip_price(codec: CursorCodec) -> None:
    fingerprint = filter_fingerprint({"category": "footwear", "status": "active"})
    encoded = codec.encode(
        sort_value="1000",
        product_id=__import__("uuid").UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        sort_mode="price_asc",
        fingerprint=fingerprint,
    )
    sort_value, product_id = codec.decode(
        encoded,
        fingerprint=fingerprint,
        sort_mode="price_asc",
    )
    assert sort_value == 1000
    assert isinstance(sort_value, int)


def test_cursor_round_trip_updated(codec: CursorCodec) -> None:
    from uuid import UUID

    fingerprint = filter_fingerprint({"category": "footwear", "status": "active"})
    encoded = codec.encode(
        sort_value="2024-01-01T00:00:00+00:00",
        product_id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        sort_mode="updated_desc",
        fingerprint=fingerprint,
    )
    sort_value, product_id = codec.decode(
        encoded,
        fingerprint=fingerprint,
        sort_mode="updated_desc",
    )
    assert sort_value.isoformat() == "2024-01-01T00:00:00+00:00"


def test_cursor_rejects_filter_mismatch(codec: CursorCodec) -> None:
    from uuid import UUID

    fingerprint = filter_fingerprint({"category": "footwear", "status": "active"})
    encoded = codec.encode(
        sort_value="1000",
        product_id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        sort_mode="price_asc",
        fingerprint=fingerprint,
    )
    with pytest.raises(ValidationError):
        codec.decode(
            encoded,
            fingerprint=filter_fingerprint({"category": "apparel", "status": "active"}),
            sort_mode="price_asc",
        )


def test_should_bypass_cache_compound_header() -> None:
    assert should_bypass_cache("max-age=0, no-cache")
    assert should_bypass_cache("no-store")
    assert not should_bypass_cache("max-age=60")


def test_state_transition_error_type() -> None:
    with pytest.raises(InvalidStateTransitionError):
        validate_state_transition(ProductStatus.ARCHIVED, ProductStatus.ACTIVE)


def test_idempotency_request_hash_stable() -> None:
    payload = {"sku": "A-1", "name": "Shoe", "category_slug": "footwear", "price_cents": 1000}
    assert idempotency_request_hash(payload) == idempotency_request_hash(payload)


def test_startup_rejects_insecure_production_defaults() -> None:
    settings = Settings(
        environment="production",
        dev_auth_bypass=True,
        dev_admin_token="dev-admin-token",
        cursor_secret="change-me-in-production-cursor-secret",
    )
    with pytest.raises(RuntimeError):
        validate_startup_settings(settings)
