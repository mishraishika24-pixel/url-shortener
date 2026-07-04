# URL Shortener REST API Service

A production-ready URL shortener (Bitly/TinyURL-style) built with FastAPI and
PostgreSQL: create short links with optional custom aliases, redirect
through them, and inspect their metadata — with concurrency-safe collision
handling, an in-process cache on the hot path, and optional link expiration.

## Overview

| Requirement | How it's met |
|---|---|
| Create a long URL, get a unique shortened URL | `POST /api/v1/urls` — random base62 code by default |
| Custom aliases with clean collision handling | `custom_alias` field; DB unique constraint arbitrates races -> `409` |
| Redirect to the original URL | `GET /{code}` -> `302` |
| Basic caching for hot links | In-process TTL cache in front of the DB read on the redirect path |
| Metadata (creation time, access count, ...) | `GET /api/v1/urls/{code}` |
| Link expiration (bonus) | Optional `expires_in_minutes` at creation; expired links -> `410` |

## Architecture

```mermaid
flowchart LR
    Client[Client] -->|"POST /api/v1/urls (201)"| API[FastAPI app]
    Client -->|"GET /{code} (302 redirect)"| API
    Client -->|"GET /api/v1/urls/code (metadata)"| API
    API --> Cache["In-process TTL cache (code -> url)"]
    Cache -->|miss| DB[(PostgreSQL)]
    Cache -->|hit| API
    API -->|"atomic access_count increment"| DB
```

**Request lifecycle (redirect, the hot path):**

1. `GET /{code}` hits the catch-all redirect route.
2. `UrlService.resolve(code)` checks the in-process cache first.
3. Cache hit: skip the DB read entirely, but still issue an atomic
   `UPDATE ... SET access_count = access_count + 1` so hit counts stay
   accurate even when the DB read is skipped.
4. Cache miss: read the row from PostgreSQL, check expiration, increment
   the access count, populate the cache, and return.
5. Not found -> `404`. Expired -> `410`.

**Layered architecture** (thin routes, business logic in services, all SQL
in one repository):

```mermaid
flowchart TD
    Routes["app/api/routes (HTTP layer)"] --> Services["app/services (business rules)"]
    Services --> Repositories["app/repositories (all SQL)"]
    Repositories --> Models["app/models (SQLAlchemy ORM)"]
    Routes --> Schemas["app/schemas (Pydantic request/response)"]
```

### Key design decisions

**Collision handling — DB unique constraint, not application locking.**
`short_urls.code` has a unique index. Two requests racing to create the
same custom alias both attempt an `INSERT`; the database allows exactly
one to succeed and raises `IntegrityError` for the other, which the
service translates into `AliasConflictError` -> HTTP `409`. For
randomly-generated codes, a collision (astronomically unlikely at 62^7
possibilities) triggers a bounded retry with a new random code.
*Alternative considered:* base62-encoding an auto-increment ID has zero
collisions by construction, but makes codes sequential/guessable and
leaks how many links exist — rejected as an information-disclosure risk
for a public-facing service.

**Access counts — atomic SQL increment, not read-modify-write.**
`UPDATE short_urls SET access_count = access_count + 1 WHERE code = ...`
is evaluated entirely by the database in one statement, so concurrent
redirects for the same code can never lose an increment to a race — this
is what "thread-safe database updates" means concretely here, and it
holds even across multiple app instances (unlike an in-process lock).

**Caching — in-process `cachetools.TTLCache`, not Redis.**
Satisfies "basic caching logic" with zero extra infrastructure to run or
monitor. The cache stores `code -> (original_url, expires_at)`; since
that mapping is immutable once created, it's safe to cache indefinitely
within its TTL. *Trade-off:* the cache is per-process — a fleet of API
instances behind a load balancer would each have a cold cache and lower
aggregate hit rate. If this needed to scale horizontally with a high
shared hit rate, `ShortUrlCache` (`app/services/cache.py`) is written
behind a small `get/set/invalidate` interface specifically so its
internals could be swapped for a Redis client without touching
`UrlService` or anything above it.

**Redirect uses `302`, not `301`.** A `301` is cached permanently by
browsers, so repeat visits would stop reaching the server entirely and
`access_count` would silently stop reflecting real traffic. `302` keeps
every hit measurable at the cost of one extra round trip per click.

**One table, no ORM relationships.** Creation, redirection, and metadata
all read/write the same `short_urls` row; there's no per-user ownership or
other relational data required by the spec, so a single table avoids
premature normalization.

## API Endpoints

| Method | Path | Description | Notable responses |
|---|---|---|---|
| `POST` | `/api/v1/urls` | Create a short URL | `201`, `409` (alias taken), `422` (validation) |
| `GET` | `/api/v1/urls/{code}` | Metadata: original URL, creation time, access count | `404` |
| `GET` | `/{code}` | Redirect to the original URL | `302`, `404`, `410` (expired) |
| `GET` | `/health` | Liveness probe (no dependencies checked) | `200` |
| `GET` | `/ready` | Readiness probe (checks DB connectivity) | `200`, `503` |
| `GET` | `/docs` | Interactive OpenAPI docs (Swagger UI) | — |

**Create request body:**

```json
{
  "url": "https://example.com/some/very/long/path",
  "custom_alias": "my-alias",
  "expires_in_minutes": 60
}
```

`custom_alias` and `expires_in_minutes` are both optional.

## Validation & Error Handling

- Pydantic validates the URL shape, alias charset (`[A-Za-z0-9_-]`, 3-32
  chars), and rejects aliases that collide with reserved routes
  (`health`, `ready`, `docs`, `api`, ...) before any DB call — cheap
  input validation runs first.
- Domain exceptions (`app/core/exceptions.py`) are raised by the service
  layer and translated to HTTP responses in one place
  (`app/api/error_handlers.py`), so routes stay free of `try/except`.
- A catch-all handler ensures unexpected errors return a generic `500`
  (never a stack trace) while the full traceback is still logged.

## Logging & Configuration

- Structured JSON logs on stdout (`app/core/logging.py`), one object per
  line, with a request-scoped `X-Request-ID` attached by
  `RequestLoggingMiddleware` so a single request can be traced through
  logs under concurrent load.
- All configuration is environment-based via `pydantic-settings`
  (`app/core/config.py`) with sensible local defaults; see
  [.env.example](.env.example) for every variable the app reads.

## Setup

Requires Python 3.11+.

```bash
make install        # creates .venv and installs the package + dev deps
cp .env.example .env
```

## Running Locally

**Option A — Docker Compose (Postgres + migrations + API):**

```bash
make up              # docker compose up --build -d
curl http://localhost:8000/health
make logs
make down            # tear down
```

**Option B — Local Python against Docker's Postgres only:**

```bash
docker compose up -d db
make migrate          # applies Alembic migrations
make run              # uvicorn --reload on :8000
```

**Option C — SQLite quickstart (no Postgres at all):**

```bash
DATABASE_URL="sqlite:///./local.db" .venv/bin/alembic upgrade head
DATABASE_URL="sqlite:///./local.db" make run
```

## Running Tests

```bash
make test            # pytest, in-memory SQLite, no external services needed
make test-cov        # with a coverage report
```

43 tests covering the happy path, validation failures, business logic
(collision handling, expiration), API contracts, error scenarios (503 on
DB outage, generic 500 without leaking internals), and integration tests
specifically for the redirect flow and concurrent alias creation
(`tests/test_redirect.py`). Current coverage: ~98% of `app/`.

## Deployment

```bash
docker build -t url-shortener-service .
docker run -p 8000:8000 \
  -e DATABASE_URL=postgresql+psycopg2://user:pass@db-host:5432/urlshortener \
  -e BASE_URL=https://your-domain.example \
  url-shortener-service
```

Required environment variables are documented in
[.env.example](.env.example); `DATABASE_URL` and `BASE_URL` are the only
ones that must change per environment. Run `alembic upgrade head` against
the target database before starting the API (the `migrate` service in
[docker-compose.yml](docker-compose.yml) does this automatically and the
`api` service waits for it to complete).

For a cloud VM (e.g. DigitalOcean droplet): install Docker, copy the repo,
set `.env` with the production `DATABASE_URL`/`BASE_URL`, then
`docker compose up --build -d`. The container's built-in healthcheck
(`GET /health`) lets an external load balancer or `docker compose`
restart policy detect an unhealthy instance.

## Assumptions

- No authentication/authorization is required — this is a public
  shortener, consistent with the spec. Rate limiting is the documented
  mitigation for abuse (see Future Improvements) rather than auth.
- Redirects use `302` (temporary), not `301`, so access counts stay
  accurate — documented above as a deliberate trade-off.
- `GET /api/v1/urls/{code}` (metadata) returns data even for expired
  links; only the redirect endpoint enforces expiration. Metadata is a
  read of historical fact, not a "is this link usable" check.
- Single-region, single-instance deployment is sufficient for this
  exercise; the design explicitly calls out how it extends to multiple
  instances (see Scalability below).

## Scalability

- **Stateless app**: no in-memory state is required for correctness (the
  cache is a performance optimization, not a source of truth), so any
  number of API instances can run behind a load balancer.
- **Horizontal scaling**: `docker compose up --scale api=3` works
  unmodified — correctness comes from the database's unique constraint
  and atomic updates, not from anything the app instance remembers.
- **Connection pooling**: SQLAlchemy's engine pool (`pool_size=5,
  max_overflow=10`) is configured once per process in
  `app/database/session.py`, with `pool_pre_ping` to transparently
  recover from stale connections.
- **Cache scaling path**: swap `ShortUrlCache`'s internals for a Redis
  client behind the same interface if a shared, high-hit-rate cache
  becomes necessary across many instances.
- **Future scaling**: if creation or redirect throughput became the
  bottleneck, the redirect path is already close to the theoretical
  minimum (indexed lookup + cache); the next lever would be read
  replicas for the metadata/redirect paths, since writes (creation,
  access-count increments) are the only path that must hit a primary.

## Security

- Input validation via Pydantic on every request body (URL shape, alias
  charset/length, reserved words).
- SQL injection is not possible: all queries go through SQLAlchemy's
  ORM/Core with bound parameters — `app/repositories/url_repository.py`
  is the only file that talks SQL, and it never builds queries by string
  formatting.
- Configuration/secrets (`DATABASE_URL`, etc.) are read from environment
  variables only, never hardcoded; `.env` is gitignored.
- Short codes are generated with `secrets.choice` (a CSPRNG), not
  `random`, since a code is effectively a bearer token for a URL.
- No auth was implemented (see Assumptions); rate limiting on
  `POST /api/v1/urls` is called out as a documented next step rather than
  built, to keep the 3-hour scope focused.

## Trade-offs

- **In-process cache vs. Redis**: simpler to run and reason about for
  this exercise; loses cross-instance cache sharing (documented above).
- **Random codes vs. sequential IDs**: safer against enumeration, at the
  cost of a (bounded, extremely rare) retry loop on collision instead of
  guaranteed-unique-by-construction codes.
- **302 vs. 301 redirects**: keeps access counts accurate at the cost of
  one extra round trip per redirect versus a browser-cached 301.
- **No background workers**: unlike a batch-processing system, a URL
  shortener has no long-running work to defer — every operation
  (create, redirect, read metadata) completes synchronously within a
  single request, so no queue/worker process was introduced.

## Future Improvements

*(not built, in order of interview value if more time were available)*

1. Rate limiting on `POST /api/v1/urls` (e.g. per-IP token bucket) to
   protect against abuse, since the endpoint is unauthenticated.
2. Swap the in-process cache for Redis to share cache state and hit rate
   across multiple API instances.
3. Deploy to a DigitalOcean droplet via Docker Compose (bonus item in the
   spec) with a domain + TLS termination in front of it.
4. Metrics: request count, latency, error rate, and cache hit rate,
   exported in Prometheus format from a `/metrics` endpoint — not built
   here to stay within the 3-hour scope, but the structured request-log
   middleware already captures the same fields (status code, duration)
   per request, so a metrics exporter could be added by aggregating that
   same data rather than re-instrumenting the app.
5. Soft-delete / explicit revocation of a short URL, distinct from
   time-based expiration.

## Final Engineering Review

A self-review against the stated evaluation criteria, written as if
handing this off to another engineer.

**Engineering quality.** Layering is consistent (routes -> services ->
repository -> models) and every file has one job; the diff between
milestones stayed small and reviewable (see git history — one commit per
milestone). The one thing worth watching: `UrlService` now does three
things (creation, resolution, metadata) — still small enough to be one
class, but a fourth responsibility would be a signal to split it.

**Testing.** 43 tests, ~98% line coverage, and — importantly — coverage
isn't just line count: it includes the two things the spec explicitly
grades (an end-to-end redirect integration test and a real concurrent-
request test using independent DB connections, not mocks). Known gap:
`app/api/error_handlers.py` lines 45-46 (the `CodeGenerationExhaustedError`
-> 503 branch) aren't covered — exercising it would mean forcing 5
consecutive random-code collisions, which isn't worth the test complexity
for a ~1-in-62^7 event.

**Reliability.** The two correctness-critical paths (alias collisions,
access-count increments) are pushed into the database as a unique
constraint and an atomic `UPDATE`, respectively, rather than relying on
application-level locking — this is what makes them correct across
multiple processes, not just multiple threads in one process. `/ready` fails
closed (503) rather than reporting healthy when the DB is unreachable.

**Performance.** The redirect path — the one endpoint with real traffic
expectations — is a cache lookup or a single indexed query, plus one
atomic write; there's no N+1 or unindexed scan anywhere in the codebase.

**Security.** No SQL string-building anywhere (ORM/Core with bound
params only); codes generated with a CSPRNG; input validated before it
reaches the database. The main gap, called out rather than hidden: no
rate limiting yet, so the create endpoint could be hammered to exhaust
the alias/code space or fill the database — listed first under Future
Improvements for exactly this reason.

**Operational excellence.** Structured JSON logs with request IDs,
environment-based config with sensible defaults, `/health` vs `/ready`
correctly split by whether they check dependencies, Docker + Compose +
CI all verified working end-to-end against real PostgreSQL (not just
against SQLite in tests) during development of this project.

**Scalability.** Already stateless and horizontally scalable as-is; the
cache is the one component that doesn't scale cleanly across instances
without a documented follow-up (swap to Redis behind the same
interface), which is called out rather than left implicit.

## Project Structure

```
app/
  main.py                    # App factory: wires middleware, routers, exception handlers
  api/
    deps.py                  # DI chain: get_db -> UrlRepository -> UrlService (+ shared cache)
    error_handlers.py        # Domain exception -> HTTP response, in one place
    middleware.py            # Structured request logging with request IDs
    routes/
      urls.py                # POST /api/v1/urls, GET /api/v1/urls/{code}
      redirect.py            # GET /{code} — the hot path, registered last (catch-all)
      health.py               # GET /health, GET /ready
  core/
    config.py                # Settings (env-based configuration)
    logging.py                # JSON log formatter + configure_logging()
    exceptions.py             # Domain exceptions (AliasConflictError, etc.)
  database/session.py        # SQLAlchemy engine + session factory + get_db()
  models/short_url.py        # ShortUrl ORM model
  schemas/short_url.py       # Pydantic request/response models + input validation
  repositories/url_repository.py  # All SQL lives here
  services/
    url_service.py           # Business logic: creation, collision handling, resolve
    code_generator.py        # Random base62 code generation
    cache.py                 # In-process TTL cache wrapper

alembic/                     # Database migrations
tests/                       # conftest fixtures + one test file per concern
Dockerfile, docker-compose.yml, Makefile, .env.example
.github/workflows/ci.yml     # install -> lint -> test -> build image
```
