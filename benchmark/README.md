# Catalog benchmarks

These scripts seed CockroachDB and measure API boundary latency. Run migrations and start
the API before using them. The write benchmark creates persistent products, so run it only
against a disposable or explicitly designated benchmark environment.

## Seed a realistic catalog

The seed script inserts active products in batches using the three categories created by
`migrations/001_init.sql`. Re-running it with the same prefix and index range is safe:
existing SKUs are skipped.

```bash
python benchmark/seed.py --count 100000 --batch-size 1000
```

Use a unique prefix or index range for another dataset:

```bash
python benchmark/seed.py --count 100000 --prefix BENCH-RUN-2 --start-index 100000
```

## Measure read latency

This uses a representative mix of indexed list queries. The default warmup populates the
cache; include `--bypass-cache` to measure the uncached read path.

```bash
python benchmark/read_latency.py --requests 1000 --concurrency 25 --output benchmark/results/read.json
python benchmark/read_latency.py --bypass-cache --requests 1000 --concurrency 25
```

To benchmark a cached product detail endpoint, pass an ID obtained from the API:

```bash
python benchmark/read_latency.py --mode detail --product-id <uuid>
```

## Measure write latency

The write benchmark sends authenticated `POST /v1/products` requests with unique SKUs and
idempotency keys. Its default token matches local development settings (`DEV_ADMIN_TOKEN`).

```bash
python benchmark/write_latency.py --requests 100 --concurrency 5 --output benchmark/results/write.json
```

Pass `--auth-token` for a non-local environment. In production, provide a JWT with
`catalog:write` or `catalog:admin` scope instead of the development token. Each script prints a JSON report containing
throughput, status counts, failures, and min/mean/p50/p95/p99/max latency in milliseconds.

Reports are written to `benchmark/results/` (gitignored).

## Local baseline (2026-07-29)

Run against Docker Compose on localhost with **100,000** active products seeded via
`benchmark/seed.py`.

| Benchmark | Requests | Concurrency | p50 (ms) | p95 (ms) | p99 (ms) | Throughput |
| --------- | -------- | ----------- | -------- | -------- | -------- | ---------- |
| Cached list reads | 250 | 10 | 28.57 | 58.13 | 89.55 | 290.54 req/s |
| Uncached list reads (`--bypass-cache`) | 250 | 10 | 67.25 | 86.14 | 141.63 | 144.35 req/s |
| Product creates (`POST /v1/products`) | 30 | 3 | 90.44 | 112.75 | 113.89 | 34.98 req/s |

All runs completed with **0 failed responses**. Seed throughput was ~542 rows/s
(100,000 products in ~184 s).

These results meet the initial service-level objectives for local validation:

- cached list reads: p95 < 100 ms
- uncached indexed list reads: p95 < 250 ms
- successful writes: p95 < 500 ms
