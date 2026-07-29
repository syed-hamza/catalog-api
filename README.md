# Product Catalog API

Production-minded product catalog backend optimized for read-heavy traffic, filtered pagination, and reliable product administration.

## Design rationale

This service is built for a catalog where **browsing dominates writes**: many clients list and filter products, while a smaller admin surface creates and updates them. The design optimizes that shape without sacrificing write correctness.

**Correctness lives in one place.** `product_master` is the only authoritative product table. Redis entries, indexes, and list cache keys are all derived from it. There is no denormalized write path to keep in sync.

**Reads scale through indexes and cache, not scans.** List and filter queries use partial indexes aligned to real browse patterns (category, price, sort). Keyset pagination keeps deep pages fast and stable; offset pagination is avoided because it degrades as clients page further into the catalog.

**Writes stay strongly consistent; browse reads can be slightly stale.** Creates, updates, and deletes commit in CockroachDB before a success response is returned. Public browse traffic may use follower reads and Redis cache-aside with short TTLs. Cache loss or invalidation delay affects latency, not correctness. Clients that need read-after-write can bypass cache with `Cache-Control: no-cache`.

**Each layer has a clear job.** Handlers validate and map HTTP contracts. Domain services enforce business rules, pagination, and cache policy. Repositories own SQL. That separation keeps endpoints thin and makes the read/write paths testable in isolation.

**The stack matches the workload.** FastAPI and async I/O suit concurrent HTTP, database, and cache calls. CockroachDB provides relational constraints, transactions, and a path to multi-region deployment without manual sharding. Redis removes repeated work on hot product and list reads. OpenAPI-backed `/v1` contracts keep client integration explicit and versioned.

## Architecture

- **FastAPI** REST API with versioned `/v1` endpoints
- **CockroachDB** distributed SQL system of record (`product_master` is canonical)
- **Redis** cache-aside for hot product detail and list reads
- **Structured JSON logging**, Prometheus metrics, health/readiness probes
- **JWT auth boundary** with local dev token bypass; Okta integration is a deployment TODO

```mermaid
flowchart LR
client[CatalogClient] --> api[FastAPICatalogAPI]
api --> cache[RedisCache]
api --> db[CockroachDB]
writer[AdminClient] --> api
```



## Quick start

```bash
cp .env.example .env
make up
```

API: `http://localhost:8080`
Docs: `http://localhost:8080/docs`
Cockroach admin UI: `http://localhost:8081`

Run migrations and seed locally (requires CockroachDB and Redis on localhost):

```bash
make migrate
make seed
```

When running inside Docker Compose, services use internal hostnames (`cockroachdb`, `redis`). For host commands, use `localhost` as shown in `.env.example`.

## Endpoints


| Method | Path                | Description                             |
| ------ | ------------------- | --------------------------------------- |
| GET    | `/healthz`          | Liveness                                |
| GET    | `/readyz`           | Readiness (DB + Redis)                  |
| GET    | `/metrics`          | Prometheus metrics                      |
| GET    | `/v1/products`      | List/filter products                    |
| POST   | `/v1/products`      | Create product (auth required)          |
| GET    | `/v1/products/{id}` | Get product                             |
| PATCH  | `/v1/products/{id}` | Update product (auth + `If-Match`)      |
| DELETE | `/v1/products/{id}` | Soft-delete product (auth + `If-Match`) |
| GET    | `/v1/categories`    | List categories                         |


### Example: list with filters

```bash
curl "http://localhost:8080/v1/products?category=footwear&min_price=5000&max_price=20000&sort=price_asc&limit=25"
```

Response uses keyset pagination:

```json
{
  "items": [...],
  "next_cursor": "opaque-cursor",
  "filters": {
    "category": "footwear",
    "min_price": 5000,
    "max_price": 20000,
    "sort": "price_asc",
    "limit": 25
  }
}
```

### Example: create product

```bash
curl -X POST http://localhost:8080/v1/products \
  -H "Authorization: Bearer dev-admin-token" \
  -H "Content-Type: application/json" \
  -d '{
    "sku": "AIR-001",
    "name": "Air Runner",
    "category_slug": "footwear",
    "price_cents": 12999,
    "status": "active"
  }'
```

## Consistency model

- Writes are strongly consistent and durable in CockroachDB.
- Browse reads may use follower reads and Redis cache with short TTLs.
- Send `Cache-Control: no-cache` for read-after-write consistency on reads.

## Configuration

See `[.env.example](.env.example)` for all settings, including:

- `DATABASE_URL`, `REDIS_URL`
- cache TTLs and jitter
- follower read toggle
- JWT/Okta settings (`JWT_ENABLED`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_JWKS_URL`)
- `DEV_AUTH_BYPASS` and `DEV_ADMIN_TOKEN` for local admin writes and benchmarks
- `METRICS_ENABLED` and `METRICS_ALLOWED_IPS` for Prometheus exposure policy
- `RATE_LIMIT_FAIL_CLOSED_ON_READ` for explicit read-side Redis outage behavior
- `TRUSTED_PROXY_IPS` and `TRUST_FORWARDED_FOR` for ingress-aware rate limiting

### Host vs Docker networking

- Run `make migrate`, `make seed`, and `make run` on the host with `DATABASE_URL=postgresql://root@localhost:26257/catalog?sslmode=disable`.
- Docker Compose overrides service DNS names (`cockroachdb`, `redis`) inside containers.
- Run integration tests on the host with `make test-integration`, which pins localhost service URLs.

### Production settings

Outside `ENVIRONMENT=development`, startup enforces:

- JWT enabled with issuer, audience, and JWKS configured
- non-default `DEV_ADMIN_TOKEN`, `CURSOR_SECRET`, and disabled dev auth bypass
- explicit CORS origins (no wildcard)
- metrics allowlist when metrics are enabled

`deploy/docker-compose.yml` is intended for local development only. CockroachDB and Redis run without TLS or authentication in that stack.

## Development commands

```bash
make install
make run
make test
make test-integration
make lint
make typecheck
make generate-openapi
make load-test
```

## Benchmarks

Scripts in `benchmark/` seed CockroachDB and measure API boundary latency. See
`[benchmark/README.md](benchmark/README.md)` for usage.

```bash
python benchmark/seed.py --count 100000 --batch-size 1000
python benchmark/read_latency.py --requests 250 --concurrency 10
python benchmark/read_latency.py --bypass-cache --requests 250 --concurrency 10
python benchmark/write_latency.py --requests 30 --concurrency 3
```

### Local baseline (2026-07-29)

Measured on Docker Compose with **100,000** active products.


| Benchmark           | p95 latency | Throughput | SLO target   |
| ------------------- | ----------- | ---------- | ------------ |
| Cached list reads   | 58 ms       | 291 req/s  | p95 < 100 ms |
| Uncached list reads | 86 ms       | 144 req/s  | p95 < 250 ms |
| Product creates     | 113 ms      | 35 req/s   | p95 < 500 ms |


## Production TODOs

- Configure Okta tenant, scopes (`catalog:write`, `catalog:admin`), JWKS, and secret delivery
- Provision managed multi-region CockroachDB and Redis
- Configure edge TLS, WAF, CDN/load balancer, and observability platform integration
- Complete security/privacy governance reviews and finalize SLOs from load testing
