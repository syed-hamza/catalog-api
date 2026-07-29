from __future__ import annotations

import argparse
import asyncio
import random
import uuid

import asyncpg

CATEGORIES = [
    ("footwear", "11111111-1111-1111-1111-111111111111"),
    ("apparel", "22222222-2222-2222-2222-222222222222"),
    ("accessories", "33333333-3333-3333-3333-333333333333"),
]


async def seed(database_url: str, count: int) -> None:
    conn = await asyncpg.connect(database_url)
    try:
        for index in range(count):
            category_slug, category_id = random.choice(CATEGORIES)
            sku = f"SKU-{index:06d}"
            price = random.randint(1000, 25000)
            await conn.execute(
                """
                INSERT INTO product_master (
                    id, sku, name, description, category_id, price_cents, currency,
                    attributes, status
                )
                VALUES ($1, $2, $3, $4, $5::uuid, $6, 'USD', $7::jsonb, 'active')
                ON CONFLICT (sku) DO NOTHING
                """,
                uuid.uuid4(),
                sku,
                f"Product {index}",
                f"Description for product {index}",
                category_id,
                price,
                '{"color":"black"}',
            )
        print(f"seeded up to {count} products")
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument(
        "--database-url",
        default="postgresql://root@localhost:26257/catalog?sslmode=disable",
    )
    args = parser.parse_args()
    asyncio.run(seed(args.database_url, args.count))


if __name__ == "__main__":
    main()
