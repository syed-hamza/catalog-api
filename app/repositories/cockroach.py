from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import asyncpg

from app.catalog.models import Category, ListProductsQuery, Product, ProductStatus, SortMode
from app.catalog.validation import CursorCodec, filter_fingerprint
from app.config import Settings
from app.repositories.protocol import CatalogRepository


class ConflictError(Exception):
    pass


class DuplicateSKUError(Exception):
    pass


class IdempotencyMismatchError(Exception):
    pass


class CatalogRepositoryError(Exception):
    pass


def _row_to_product(row: asyncpg.Record) -> Product:
    return Product(
        id=row["id"],
        sku=row["sku"],
        name=row["name"],
        description=row["description"],
        category_id=row["category_id"],
        category_slug=row["category_slug"],
        price_cents=row["price_cents"],
        currency=row["currency"],
        attributes=json.loads(row["attributes"])
        if isinstance(row["attributes"], str)
        else row["attributes"],
        status=ProductStatus(row["status"]),
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )


class CockroachCatalogRepository(CatalogRepository):
    def __init__(self, pool: asyncpg.Pool, settings: Settings, cursor_codec: CursorCodec) -> None:
        self._pool = pool
        self._settings = settings
        self._cursor_codec = cursor_codec

    def _follower_time_clause(self) -> str:
        return f"'-{self._settings.follower_read_staleness}'"

    async def _fetch(
        self,
        conn: asyncpg.Connection,
        sql: str,
        *args: Any,
        use_follower_read: bool,
    ) -> list[asyncpg.Record]:
        if use_follower_read and self._settings.follower_reads_enabled:
            async with conn.transaction():
                await conn.execute(
                    f"SET TRANSACTION AS OF SYSTEM TIME {self._follower_time_clause()}"
                )
                rows = await conn.fetch(sql, *args)
                return list(rows)
        rows = await conn.fetch(sql, *args)
        return list(rows)

    async def _fetchrow(
        self,
        conn: asyncpg.Connection,
        sql: str,
        *args: Any,
        use_follower_read: bool,
    ) -> asyncpg.Record | None:
        if use_follower_read and self._settings.follower_reads_enabled:
            async with conn.transaction():
                await conn.execute(
                    f"SET TRANSACTION AS OF SYSTEM TIME {self._follower_time_clause()}"
                )
                return await conn.fetchrow(sql, *args)
        return await conn.fetchrow(sql, *args)

    async def ping(self) -> None:
        async with self._pool.acquire() as conn:
            await conn.fetchval("SELECT 1")

    async def list_categories(self, *, use_follower_read: bool) -> list[Category]:
        async with self._pool.acquire() as conn:
            rows = await self._fetch(
                conn,
                "SELECT id, slug, name, created_at, updated_at FROM categories ORDER BY slug",
                use_follower_read=use_follower_read,
            )
        return [Category(**dict(row)) for row in rows]

    async def get_category_by_slug(self, slug: str) -> Category | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT id, slug, name, created_at, updated_at FROM categories WHERE slug = $1",
                slug,
            )
        return Category(**dict(row)) if row else None

    async def category_exists(self, category_id: UUID) -> bool:
        async with self._pool.acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM categories WHERE id = $1", category_id)
        return exists is not None

    async def get_idempotent_product_id(self, key: str) -> UUID | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT product_id
                FROM idempotency_keys
                WHERE key = $1 AND expires_at > now()
                """,
                key,
            )
        return row["product_id"] if row else None

    async def create_product(
        self,
        *,
        sku: str,
        name: str,
        description: str | None,
        category_id: UUID,
        price_cents: int,
        currency: str,
        attributes: dict[str, Any],
        status: ProductStatus,
        idempotency_key: str | None,
        request_hash: str | None = None,
        subject: str | None = None,
    ) -> Product:
        if idempotency_key:
            async with self._pool.acquire() as conn:
                existing = await conn.fetchrow(
                    """
                    SELECT product_id, request_hash, subject
                    FROM idempotency_keys
                    WHERE key = $1 AND expires_at > now()
                    """,
                    idempotency_key,
                )
            if existing:
                if (
                    request_hash
                    and existing["request_hash"]
                    and existing["request_hash"] != request_hash
                ) or (
                    subject and existing["subject"] and existing["subject"] != subject
                ):
                    raise IdempotencyMismatchError(
                        "idempotency key reused with different request"
                    )
                product = await self.get_product_by_id(
                    existing["product_id"],
                    include_non_active=True,
                    use_follower_read=False,
                )
                if product:
                    return product

        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM idempotency_keys WHERE expires_at <= now()")
            try:
                product_id = await conn.fetchval(
                    """
                    INSERT INTO product_master (
                        sku, name, description, category_id, price_cents, currency,
                        attributes, status
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8)
                    RETURNING id
                    """,
                    sku,
                    name,
                    description,
                    category_id,
                    price_cents,
                    currency,
                    json.dumps(attributes),
                    status.value,
                )
            except asyncpg.UniqueViolationError as exc:
                if idempotency_key:
                    replay_id = await self.get_idempotent_product_id(idempotency_key)
                    if replay_id:
                        product = await self.get_product_by_id(
                            replay_id,
                            include_non_active=True,
                            use_follower_read=False,
                        )
                        if product:
                            return product
                raise DuplicateSKUError("sku already exists") from exc

            if idempotency_key:
                try:
                    await conn.execute(
                        """
                        INSERT INTO idempotency_keys (
                            key, product_id, expires_at, request_hash, subject
                        )
                        VALUES ($1, $2, now() + interval '24 hours', $3, $4)
                        """,
                        idempotency_key,
                        product_id,
                        request_hash,
                        subject,
                    )
                except asyncpg.UniqueViolationError:
                    replay_id = await self.get_idempotent_product_id(idempotency_key)
                    if replay_id:
                        product = await self.get_product_by_id(
                            replay_id,
                            include_non_active=True,
                            use_follower_read=False,
                        )
                        if product:
                            return product
                    raise

        product = await self.get_product_by_id(
            product_id, include_non_active=True, use_follower_read=False
        )
        if not product:
            raise CatalogRepositoryError("failed to load created product")
        return product

    async def _get_product_by_id_conn(
        self,
        conn: asyncpg.Connection,
        product_id: UUID,
        *,
        include_non_active: bool,
    ) -> Product | None:
        status_clause = (
            "" if include_non_active else "AND p.status = 'active' AND p.deleted_at IS NULL"
        )
        row = await conn.fetchrow(
            f"""
            SELECT
                p.id, p.sku, p.name, p.description, p.category_id, c.slug AS category_slug,
                p.price_cents, p.currency, p.attributes, p.status, p.version,
                p.created_at, p.updated_at, p.deleted_at
            FROM product_master p
            JOIN categories c ON c.id = p.category_id
            WHERE p.id = $1 {status_clause}
            """,
            product_id,
        )
        return _row_to_product(row) if row else None

    async def get_product_by_id(
        self,
        product_id: UUID,
        *,
        include_non_active: bool,
        use_follower_read: bool,
    ) -> Product | None:
        products = "product_master AS p"
        categories = "categories AS c"
        status_clause = (
            "" if include_non_active else "AND p.status = 'active' AND p.deleted_at IS NULL"
        )
        query = f"""
            SELECT
                p.id, p.sku, p.name, p.description, p.category_id, c.slug AS category_slug,
                p.price_cents, p.currency, p.attributes, p.status, p.version,
                p.created_at, p.updated_at, p.deleted_at
            FROM {products}
            JOIN {categories} ON c.id = p.category_id
            WHERE p.id = $1 {status_clause}
        """
        async with self._pool.acquire() as conn:
            row = await self._fetchrow(
                conn,
                query,
                product_id,
                use_follower_read=use_follower_read,
            )
        return _row_to_product(row) if row else None

    async def list_products(
        self,
        query: ListProductsQuery,
        *,
        use_follower_read: bool,
    ) -> list[Product]:
        filters = query.filters
        fingerprint = filter_fingerprint(
            {
                "category": filters.category_slug,
                "min_price": filters.min_price,
                "max_price": filters.max_price,
                "status": filters.status.value,
            }
        )

        where = ["p.status = $1", "p.deleted_at IS NULL"]
        params: list[Any] = [filters.status.value]
        idx = 2

        if filters.category_slug:
            where.append(f"c.slug = ${idx}")
            params.append(filters.category_slug)
            idx += 1
        if filters.min_price is not None:
            where.append(f"p.price_cents >= ${idx}")
            params.append(filters.min_price)
            idx += 1
        if filters.max_price is not None:
            where.append(f"p.price_cents <= ${idx}")
            params.append(filters.max_price)
            idx += 1

        if query.sort == SortMode.PRICE_ASC:
            order_by = "p.price_cents ASC, p.id ASC"
            sort_mode = SortMode.PRICE_ASC.value
        elif query.sort == SortMode.PRICE_DESC:
            order_by = "p.price_cents DESC, p.id DESC"
            sort_mode = SortMode.PRICE_DESC.value
        else:
            order_by = "p.updated_at DESC, p.id DESC"
            sort_mode = SortMode.UPDATED_DESC.value

        if query.cursor:
            sort_value, product_id = self._cursor_codec.decode(
                query.cursor,
                fingerprint=fingerprint,
                sort_mode=sort_mode,
            )
            if query.sort == SortMode.PRICE_ASC:
                where.append(f"(p.price_cents, p.id) > (${idx}, ${idx + 1})")
            elif query.sort == SortMode.PRICE_DESC:
                where.append(f"(p.price_cents, p.id) < (${idx}, ${idx + 1})")
            else:
                where.append(f"(p.updated_at, p.id) < (${idx}::timestamptz, ${idx + 1})")
            params.extend([sort_value, product_id])
            idx += 2

        products_table = "product_master AS p"
        categories_table = "categories AS c"
        limit_idx = idx
        params.append(query.limit + 1)
        sql = f"""
            SELECT
                p.id, p.sku, p.name, p.description, p.category_id, c.slug AS category_slug,
                p.price_cents, p.currency, p.attributes, p.status, p.version,
                p.created_at, p.updated_at, p.deleted_at
            FROM {products_table}
            JOIN {categories_table} ON c.id = p.category_id
            WHERE {" AND ".join(where)}
            ORDER BY {order_by}
            LIMIT ${limit_idx}
        """
        async with self._pool.acquire() as conn:
            rows = await self._fetch(conn, sql, *params, use_follower_read=use_follower_read)
        return [_row_to_product(row) for row in rows]

    async def update_product(
        self,
        product_id: UUID,
        *,
        expected_version: int,
        name: str | None,
        description: str | None,
        description_set: bool,
        category_id: UUID | None,
        price_cents: int | None,
        attributes: dict[str, Any] | None,
        status: ProductStatus | None,
    ) -> Product:
        sets: list[str] = []
        params: list[Any] = []
        idx = 1

        if name is not None:
            sets.append(f"name = ${idx}")
            params.append(name)
            idx += 1
        if description_set:
            sets.append(f"description = ${idx}")
            params.append(description)
            idx += 1
        if category_id is not None:
            sets.append(f"category_id = ${idx}")
            params.append(category_id)
            idx += 1
        if price_cents is not None:
            sets.append(f"price_cents = ${idx}")
            params.append(price_cents)
            idx += 1
        if attributes is not None:
            sets.append(f"attributes = ${idx}::jsonb")
            params.append(json.dumps(attributes))
            idx += 1
        if status is not None:
            sets.append(f"status = ${idx}")
            params.append(status.value)
            idx += 1

        if not sets:
            raise CatalogRepositoryError("at least one field must be provided")

        sets.append("version = version + 1")
        sets.append("updated_at = now()")

        params.extend([product_id, expected_version])
        sql = f"""
            UPDATE product_master
            SET {", ".join(sets)}
            WHERE id = ${idx} AND version = ${idx + 1} AND deleted_at IS NULL
            RETURNING id
        """
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(sql, *params)
        if not row:
            raise ConflictError("stale version or product not found")
        product = await self.get_product_by_id(
            product_id, include_non_active=True, use_follower_read=False
        )
        if not product:
            raise CatalogRepositoryError("failed to load updated product")
        return product

    async def soft_delete_product(self, product_id: UUID, *, expected_version: int) -> None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE product_master
                SET status = 'archived',
                    deleted_at = now(),
                    version = version + 1,
                    updated_at = now()
                WHERE id = $1 AND version = $2 AND deleted_at IS NULL
                RETURNING id
                """,
                product_id,
                expected_version,
            )
        if not row:
            raise ConflictError("stale version or product not found")
