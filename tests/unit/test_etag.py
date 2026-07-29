import pytest

from app.catalog.service import CatalogService
from app.catalog.validation import ValidationError


def test_parse_if_match() -> None:
    service = CatalogService(repository=None, cache=None, cursor_codec=None)  # type: ignore[arg-type]
    assert service._parse_if_match('W/"3"') == 3


def test_parse_if_match_invalid() -> None:
    service = CatalogService(repository=None, cache=None, cursor_codec=None)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        service._parse_if_match("invalid")
