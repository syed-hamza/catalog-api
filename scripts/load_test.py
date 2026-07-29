from __future__ import annotations

import argparse
import asyncio
import random
import time

import httpx


async def run(base_url: str, reads: int, writes: int) -> None:
    headers = {"Authorization": "Bearer dev-admin-token"}
    latencies: list[float] = []

    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        for _ in range(writes):
            start = time.perf_counter()
            response = await client.post(
                "/v1/products",
                headers=headers,
                json={
                    "sku": f"LOAD-{random.randint(1, 10_000_000)}",
                    "name": "Load Test Product",
                    "category_slug": "footwear",
                    "price_cents": random.randint(1000, 50000),
                    "status": "active",
                },
            )
            latencies.append((time.perf_counter() - start) * 1000)
            if response.status_code not in {201, 409}:
                print("write failed", response.status_code, response.text)

        for _ in range(reads):
            start = time.perf_counter()
            response = await client.get(
                "/v1/products",
                params={
                    "category": random.choice(["footwear", "apparel", "accessories"]),
                    "sort": random.choice(["price_asc", "price_desc", "updated_desc"]),
                    "limit": 25,
                },
            )
            latencies.append((time.perf_counter() - start) * 1000)
            if response.status_code != 200:
                print("read failed", response.status_code, response.text)

    latencies.sort()
    p95_index = int(len(latencies) * 0.95) - 1
    print(f"requests={len(latencies)} p95_ms={latencies[p95_index]:.2f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--reads", type=int, default=500)
    parser.add_argument("--writes", type=int, default=20)
    args = parser.parse_args()
    asyncio.run(run(args.base_url, args.reads, args.writes))


if __name__ == "__main__":
    main()
