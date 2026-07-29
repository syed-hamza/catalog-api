from __future__ import annotations

import argparse
import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from common import RequestResult, print_and_optionally_save, run_workload, warm_up


def build_list_operation(
    client: httpx.AsyncClient,
    *,
    bypass_cache: bool,
    random_seed: int,
) -> Callable[[], Awaitable[RequestResult]]:
    randomizer = random.Random(random_seed)

    async def operation() -> RequestResult:
        started = time.perf_counter()
        try:
            response = await client.get(
                "/v1/products",
                params={
                    "category": randomizer.choice(["footwear", "apparel", "accessories"]),
                    "sort": randomizer.choice(["price_asc", "price_desc", "updated_desc"]),
                    "limit": 25,
                },
                headers={"Cache-Control": "no-cache"} if bypass_cache else None,
            )
            return RequestResult(
                latency_ms=(time.perf_counter() - started) * 1_000,
                status_code=response.status_code,
                success=response.status_code == 200,
            )
        except httpx.HTTPError as exc:
            return RequestResult(
                latency_ms=(time.perf_counter() - started) * 1_000,
                status_code=None,
                success=False,
                error=str(exc),
            )

    return operation


def build_detail_operation(
    client: httpx.AsyncClient,
    *,
    product_id: str,
    bypass_cache: bool,
) -> Callable[[], Awaitable[RequestResult]]:
    async def operation() -> RequestResult:
        started = time.perf_counter()
        try:
            response = await client.get(
                f"/v1/products/{product_id}",
                headers={"Cache-Control": "no-cache"} if bypass_cache else None,
            )
            return RequestResult(
                latency_ms=(time.perf_counter() - started) * 1_000,
                status_code=response.status_code,
                success=response.status_code == 200,
            )
        except httpx.HTTPError as exc:
            return RequestResult(
                latency_ms=(time.perf_counter() - started) * 1_000,
                status_code=None,
                success=False,
                error=str(exc),
            )

    return operation


async def run(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=args.base_url, timeout=args.timeout) as client:
        if args.mode == "detail":
            operation = build_detail_operation(
                client, product_id=args.product_id, bypass_cache=args.bypass_cache
            )
        else:
            operation = build_list_operation(
                client, bypass_cache=args.bypass_cache, random_seed=args.random_seed
            )
        await warm_up(operation, args.warmup)
        report = await run_workload(operation, requests=args.requests, concurrency=args.concurrency)

    report.update(
        {
            "benchmark": "read_latency",
            "timestamp": datetime.now(UTC).isoformat(),
            "base_url": args.base_url,
            "mode": args.mode,
            "cache_bypassed": args.bypass_cache,
            "warmup_requests": args.warmup,
        }
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure catalog list or detail read latency.")
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--mode", choices=("list", "detail"), default="list")
    parser.add_argument("--product-id", help="Required for --mode detail.")
    parser.add_argument("--requests", type=int, default=1_000)
    parser.add_argument("--concurrency", type=int, default=25)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--bypass-cache", action="store_true")
    parser.add_argument("--random-seed", type=int, default=42)
    parser.add_argument("--output", help="Write the JSON report to this path.")
    args = parser.parse_args()
    if args.mode == "detail" and not args.product_id:
        parser.error("--product-id is required when --mode detail")
    print_and_optionally_save(asyncio.run(run(args)), args.output)


if __name__ == "__main__":
    main()
