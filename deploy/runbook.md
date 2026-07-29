# Operational Runbook

## Startup

1. Apply migrations: `make migrate`
2. Start stack: `make up`
3. Verify readiness: `curl http://localhost:8080/readyz`

### Host vs Docker networking

- Run `make migrate`, `make seed`, and `make run` on the host with `DATABASE_URL=postgresql://root@localhost:26257/catalog?sslmode=disable`.
- Docker Compose overrides service DNS names (`cockroachdb`, `redis`) inside containers.

## Health checks

- Liveness: `GET /healthz` — no dependency calls
- Readiness: `GET /readyz` — checks CockroachDB and Redis
- Metrics: `GET /metrics` — Prometheus scrape endpoint

## Acceptance thresholds (local benchmark baseline)

| Signal | Target |
| --- | --- |
| Read p95 latency (`benchmark/read_latency.py`) | < 150 ms with warm cache |
| Write p95 latency (`benchmark/write_latency.py`) | < 300 ms |
| Cache hit ratio (`catalog_cache_hits_total / (hits + misses)`) | > 70% on repeated browse traffic |
| Error rate during load test | < 1% excluding expected 409 SKU conflicts |

## Common incidents

### Readiness failing (database)

- Confirm CockroachDB is running and reachable on port 26257
- Verify `DATABASE_URL` in environment
- Re-run migrations if schema is missing

### Readiness failing (Redis)

- Confirm Redis is running on port 6379
- Service continues serving requests with cache misses if Redis is optional; with `REDIS_REQUIRED_FOR_READINESS=true`, traffic should be drained

### Elevated latency on list endpoints

- Check cache hit rate via `catalog_cache_hits_total` / `catalog_cache_misses_total`
- Validate indexes with `EXPLAIN ANALYZE` on category + price queries
- Increase list TTLs only after measuring staleness tolerance

### Stale browse data after writes

- Expected within cache/follower-read window
- Clients requiring read-after-write should send `Cache-Control: no-cache`

### Rate limiting in multi-instance deployments

- Rate limits are enforced in Redis and shared across API replicas
- Write limits fail closed outside development when Redis is unavailable

## Metrics and proxy policy

- `/metrics` is enabled by default in development.
- Outside development, set `METRICS_ALLOWED_IPS` to the Prometheus scraper CIDRs or disable metrics with `METRICS_ENABLED=false`.
- Configure `TRUSTED_PROXY_IPS` to the immediate ingress only. `X-Forwarded-For` is honored only when the direct client IP is trusted and `TRUST_FORWARDED_FOR=true`.

## Rate limiting during Redis outages

- Write limits fail closed outside development.
- Read limits fail open by default; set `RATE_LIMIT_FAIL_CLOSED_ON_READ=true` in production if you prefer denying reads when Redis is unavailable.

## Secret rotation

- Rotate `DEV_ADMIN_TOKEN`, `CURSOR_SECRET`, and JWT issuer credentials on a regular cadence.
- After rotating signing keys, publish the new JWKS before retiring the old key and require `kid` in tokens when multiple keys are active.

## Production integrations (TODO)

- Okta tenant, scopes, JWKS, and secret delivery
- Managed multi-region CockroachDB and Redis
- Edge TLS, WAF, observability platform wiring
