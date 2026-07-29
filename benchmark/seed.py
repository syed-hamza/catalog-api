from __future__ import annotations

import argparse
import asyncio
import random
import time
import uuid

import asyncpg

CATEGORIES = (
    ("footwear", "11111111-1111-1111-1111-111111111111"),
    ("apparel", "22222222-2222-2222-2222-222222222222"),
    ("accessories", "33333333-3333-3333-3333-333333333333"),
)


async def seed(
    database_url: str,
    *,
    count: int,
    batch_size: int,
    prefix: str,
    start_index: int,
    random_seed: int,
) -> None:
    if count < 1:
        raise ValueError("count must be at least 1")
    if batch_size < 1:
        raise ValueError("batch-size must be at least 1")

    randomizer = random.Random(random_seed)
    connection = await asyncpg.connect(database_url)
    statement = """
        INSERT INTO product_master (
            id, sku, name, description, category_id, price_cents, currency,
            attributes, status
        )
        VALUES ($1, $2, $3, $4, $5::uuid, $6, 'USD', $7::jsonb, 'active')
        ON CONFLICT (sku) DO NOTHING
    """
    started = time.perf_counter()
    try:
        for batch_start in range(0, count, batch_size):
            batch_end = min(batch_start + batch_size, count)
            records = []
            for offset in range(batch_start, batch_end):
                index = start_index + offset
                _, category_id = randomizer.choice(CATEGORIES)
                records.append(
                    (
                        uuid.uuid4(),
                        f"{prefix}-{index:09d}",
                        f"Benchmark Product {index}",
                        f"Generated benchmark product {index}",
                        category_id,
                        randomizer.randint(100, 100_000),
                        '{"color":"black","benchmark":true}',
                    )
                )
            await connection.executemany(statement, records)
            print(f"seeded {batch_end}/{count}", flush=True)
    finally:
        await connection.close()

    elapsed = time.perf_counter() - started
    print(f"completed count={count} elapsed_s={elapsed:.2f} rows_per_s={count / elapsed:.2f}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Insert a repeatable, realistic product catalog directly into CockroachDB."
    )
    parser.add_argument(
        "--database-url",
        default="postgresql://root@localhost:26257/defaultdb?sslmode=disable",
    )
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--batch-size", type=int, default=1_000)
    parser.add_argument("--prefix", default="BENCH")
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--random-seed", type=int, default=42)
    args = parser.parse_args()
    asyncio.run(
        seed(
            args.database_url,
            count=args.count,
            batch_size=args.batch_size,
            prefix=args.prefix,
            start_index=args.start_index,
            random_seed=args.random_seed,
        )
    )


if __name__ == "__main__":
    main()
