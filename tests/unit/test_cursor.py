from uuid import UUID

import pytest

from app.catalog.validation import CursorCodec, ValidationError, filter_fingerprint
from app.config import Settings


@pytest.fixture
def codec() -> CursorCodec:
    return CursorCodec(Settings(cursor_secret="test-secret"))


def test_cursor_round_trip(codec: CursorCodec) -> None:
    fingerprint = filter_fingerprint({"category": "footwear", "status": "active"})
    encoded = codec.encode(
        sort_value="1000",
        product_id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        sort_mode="price_asc",
        fingerprint=fingerprint,
    )
    sort_value, product_id = codec.decode(
        encoded,
        fingerprint=fingerprint,
        sort_mode="price_asc",
    )
    assert sort_value == 1000
    assert product_id == UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


def test_cursor_rejects_filter_mismatch(codec: CursorCodec) -> None:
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
