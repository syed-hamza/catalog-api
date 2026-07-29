from __future__ import annotations

import asyncio
import json
import math
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RequestResult:
    latency_ms: float
    status_code: int | None
    success: bool
    error: str | None = None


RequestOperation = Callable[[], Awaitable[RequestResult]]


def percentile(values: list[float], value: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(value * len(ordered)) - 1)
    return ordered[index]


async def run_workload(
    operation: RequestOperation,
    *,
    requests: int,
    concurrency: int,
) -> dict[str, Any]:
    if requests < 1:
        raise ValueError("requests must be at least 1")
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")

    next_request = 0
    request_lock = asyncio.Lock()
    results: list[RequestResult] = []

    async def worker() -> None:
        nonlocal next_request
        while True:
            async with request_lock:
                if next_request >= requests:
                    return
                next_request += 1
            results.append(await operation())

    started = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(min(concurrency, requests))))
    duration_s = time.perf_counter() - started

    latencies = [result.latency_ms for result in results]
    successes = [result for result in results if result.success]
    errors = [result for result in results if result.error is not None]
    status_counts = Counter(
        str(result.status_code) for result in results if result.status_code is not None
    )

    return {
        "requests": requests,
        "concurrency": concurrency,
        "duration_s": round(duration_s, 4),
        "throughput_rps": round(requests / duration_s, 2) if duration_s else 0.0,
        "successful_responses": len(successes),
        "failed_responses": len(results) - len(successes),
        "transport_errors": len(errors),
        "status_codes": dict(sorted(status_counts.items())),
        "latency_ms": {
            "min": round(min(latencies), 2),
            "mean": round(sum(latencies) / len(latencies), 2),
            "p50": round(percentile(latencies, 0.50), 2),
            "p95": round(percentile(latencies, 0.95), 2),
            "p99": round(percentile(latencies, 0.99), 2),
            "max": round(max(latencies), 2),
        },
        "errors": sorted({result.error for result in errors if result.error})[:10],
    }


async def warm_up(operation: RequestOperation, requests: int) -> None:
    for _ in range(requests):
        await operation()


def print_and_optionally_save(report: dict[str, Any], output: str | None) -> None:
    serialized = json.dumps(report, indent=2, sort_keys=True)
    print(serialized)
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{serialized}\n", encoding="utf-8")
