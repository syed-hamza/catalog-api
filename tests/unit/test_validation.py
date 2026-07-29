import pytest

from app.catalog.models import InvalidStateTransitionError, ProductStatus, validate_state_transition
from app.catalog.validation import (
    ValidationError,
    validate_attributes,
    validate_name,
    validate_price,
    validate_price_range,
    validate_sku,
)


def test_validate_sku_normalizes_and_accepts() -> None:
    assert validate_sku(" ab-123 ") == "AB-123"


def test_validate_sku_rejects_invalid() -> None:
    with pytest.raises(ValidationError):
        validate_sku("bad sku")


def test_validate_name_required() -> None:
    with pytest.raises(ValidationError):
        validate_name("   ")


def test_validate_price_range() -> None:
    validate_price_range(100, 200)
    with pytest.raises(ValidationError):
        validate_price_range(300, 100)


def test_validate_attributes_size_limit() -> None:
    with pytest.raises(ValidationError):
        validate_attributes({"x": "y" * 5000})


def test_state_transition_rules() -> None:
    validate_state_transition(ProductStatus.DRAFT, ProductStatus.ACTIVE)
    with pytest.raises(InvalidStateTransitionError):
        validate_state_transition(ProductStatus.ARCHIVED, ProductStatus.ACTIVE)


def test_validate_price_non_negative() -> None:
    assert validate_price(0) == 0
    with pytest.raises(ValidationError):
        validate_price(-1)
