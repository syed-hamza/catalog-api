from app.cache.redis_cache import CatalogCache
from app.catalog.models import ProductFilters, ProductStatus, SortMode
from app.config import Settings


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str):
        return self.values.get(key)

    async def setex(self, key: str, ttl: int, value: str):
        self.values[key] = value

    async def delete(self, key: str):
        self.values.pop(key, None)

    async def incr(self, key: str):
        current = int(self.values.get(key, "0"))
        self.values[key] = str(current + 1)
        return current + 1

    async def ping(self):
        return True


def test_list_cache_key_changes_with_namespace() -> None:
    cache = CatalogCache(FakeRedis(), Settings())  # type: ignore[arg-type]
    filters = ProductFilters(status=ProductStatus.ACTIVE, category_slug="footwear")
    key_v1 = cache.list_key(
        filters=filters, sort=SortMode.PRICE_ASC, cursor=None, namespace_version=1
    )
    key_v2 = cache.list_key(
        filters=filters, sort=SortMode.PRICE_ASC, cursor=None, namespace_version=2
    )
    assert key_v1 != key_v2
