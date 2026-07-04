# The Complete Guide to This Project (Architecture + Code Walkthrough + Interview Prep)

This document exists so you can **explain every single part of this codebase confidently in an interview**, in plain language, without having to memorize anything. Every claim below is backed by the actual file/function it describes.

How to use it:
- Read Parts 1–3 first to get the big picture in your head.
- Read Part 5 ("Request Flows") slowly — this is what interviewers dig into hardest, because it proves you understand your own system.
- Skim Parts 6–13 once, then come back to whichever one the interviewer drills into.
- Part 15 is a bank of likely interview questions with model answers — good for a last-minute review.

---

## Part 1 — The Big Picture (explain this in 60 seconds)

**What the system does, in plain English:**

> A client sends a long URL to the API. The API creates a short code for it (either a random one, or a custom alias the client asked for), saves it in the database, and immediately hands back a short link. Later, anyone who visits that short link gets redirected straight to the original long URL, and every visit is counted. A client can also ask for metadata about a short link — when it was created, how many times it's been visited, and so on.

**Real-world analogy:** think of Bitly or TinyURL. You paste in a long link, you get back a short one, and every time someone clicks the short one, it forwards them to the real destination and quietly counts the click.

**Why is this harder than it sounds?** Two things make it a real engineering problem instead of a toy CRUD app:
1. **Two different users could ask for the same custom alias at the exact same instant.** Only one of them should get it — the other should get a clear "that's taken" error, not a silent overwrite or a crash.
2. **A popular short link might get hit thousands of times a second.** The redirect has to be fast (so it shouldn't always hit the database), and the "number of times this was clicked" counter has to stay accurate even when many redirects happen at the same time.

**One process, no background workers.** Unlike a batch-processing system, there is no long-running work to defer to a separate worker — creating a link, redirecting, and reading metadata are all fast, synchronous operations that finish within a single HTTP request. So this system is deliberately simpler than a producer/worker system: one FastAPI process, one PostgreSQL database, and an in-process cache in front of the hot path.

---

## Part 2 — Architecture Diagram and Why It Looks Like This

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

**Why PostgreSQL and not something more exotic?** There's nothing here that needs a specialized data store — one table, simple lookups by a unique code, and one counter that needs to increment safely under concurrency. Postgres does both of those (a unique index, and an atomic `UPDATE`) natively, with zero extra infrastructure.

**Why an in-process cache instead of Redis?** The spec asks for "basic caching logic," and a short code's mapping to its original URL never changes once created — it's a perfect thing to cache. An in-process cache (a Python dictionary with automatic expiry, via the `cachetools` library) gets you real caching with zero extra services to run, deploy, or monitor. The trade-off, stated up front rather than hidden: if you ran three copies of this app behind a load balancer, each copy would have its own separate cache, so the "hit rate" as a whole would be lower than with one shared cache. If that ever mattered, `ShortUrlCache` (`app/services/cache.py`) is written behind a small `get`/`set`/`invalidate` interface specifically so it could be swapped for a Redis-backed version without touching anything else in the codebase.

**Why is there no separate worker process (unlike a batch system)?** Because there's no slow work to hide from the client. Creating a short URL is one database insert. Redirecting is one cache lookup (or one indexed database read) plus one atomic counter update. Everything finishes in milliseconds, so there's nothing to hand off to a background process — introducing one here would be unjustified complexity for no benefit.

**Why is everything "stateless" (other than the cache, which is just a performance shortcut)?** The API process doesn't remember anything about "what happened before" between requests except what's in Postgres. This is what lets you run more than one copy of the app safely — kill any instance, start a new one, and nothing is lost except a warmed-up cache.

---

## Part 3 — File-by-File Guide (what every file does and why it's there)

```
app/
  main.py                       # FastAPI app factory — wires everything together
  api/
    deps.py                     # Dependency-injection factories (get_db -> repo -> service, + shared cache)
    error_handlers.py           # One place that turns exceptions into HTTP responses
    middleware.py                # Structured request logging (method/path/status/latency/request_id)
    routes/
      urls.py                   # POST /api/v1/urls (create), GET /api/v1/urls/{code} (metadata)
      redirect.py                # GET /{code} -- the hot path, registered last (it's a catch-all)
      health.py                  # GET /health (liveness), GET /ready (readiness)
  core/
    config.py                    # Settings (env-based configuration), get_settings()
    logging.py                   # JSON log formatter + configure_logging()
    exceptions.py                # Domain exceptions (AliasConflictError, ShortUrlNotFoundError, ...)
  database/
    session.py                   # SQLAlchemy engine + session factory + get_db() dependency
  models/
    short_url.py                 # The one ORM table: ShortUrl
  schemas/
    short_url.py                 # Pydantic request/response models (the API's public "shape")
  repositories/
    url_repository.py            # ALL the SQL lives here (the only file that talks to the DB directly)
  services/
    url_service.py               # Business logic: create (with collision handling), resolve, metadata
    code_generator.py            # Random base62 short-code generation
    cache.py                     # The in-process TTL cache wrapper

alembic/                         # Database migration tooling
  env.py                         # Wires Alembic to our Settings + ORM models
  versions/..._initial_schema_short_urls.py   # The one migration: creates the short_urls table

tests/
  conftest.py                    # Shared pytest fixtures (in-memory SQLite DB, test client, a special
                                  # file-based-DB client used only for the true concurrency test)
  test_code_generator.py         # Unit tests for random code generation
  test_url_repository.py         # Tests for the SQL layer (unique constraint, atomic increment)
  test_url_service.py            # Tests for business logic (collision handling, expiration)
  test_cache.py                  # Unit tests for the TTL cache wrapper itself
  test_url_service_caching.py    # Tests proving the service actually uses the cache correctly
  test_api_urls.py               # Full HTTP-level tests for create + metadata endpoints
  test_redirect.py                # Integration tests: real redirect flow + the concurrency test
  test_health.py                 # /health and /ready, including a simulated DB outage
  test_error_handling.py         # The generic-500-without-leaking-details path

Dockerfile                       # One image, used for both the API and the one-off migration container
docker-compose.yml                # Wires db + migrate + api together for local/dev use
Makefile                         # Shortcuts: make test, make lint, make up, make migrate, ...
pyproject.toml                   # Dependencies, pytest config, ruff (linter) config
.github/workflows/ci.yml          # GitHub Actions: install -> lint -> test -> build image
.env.example                     # Documents every environment variable the app reads
```

### Why this particular folder structure? (explained simply)

Each layer has **one job** and only talks to the layer directly below it:

```mermaid
flowchart TD
    Routes["api/routes (HTTP layer)"] --> Services["services (business rules)"]
    Services --> Repositories["repositories (all SQL)"]
    Repositories --> Models["models (table definitions)"]
    Routes --> Schemas["schemas (request/response shape)"]
```

- **Routes** (`app/api/routes/urls.py`, `redirect.py`) know about HTTP — status codes, path parameters — but contain almost no logic. Look at `create_short_url`: it converts the request into arguments, calls `service.create_short_url(...)`, and formats the response. That's it.
- **Services** (`UrlService`) contain the actual rules: "if a custom alias is requested and it's taken, that's a conflict," "if a code doesn't exist or has expired, that's an error," "check the cache before hitting the database." Crucially, `UrlService` knows nothing about HTTP — you could put a CLI in front of it tomorrow and it would work unchanged.
- **Repositories** (`UrlRepository`) contain **all the SQL** — the only file in the whole codebase with an `INSERT`, `UPDATE`, or `SELECT` in it. If you ever need to change a query or swap databases, you touch exactly one file.
- **Models** (`ShortUrl`) just describe what a row looks like. No behavior.

**Why does this matter for the interview?** This is what "testability" means in practice: `UrlService` is tested with a real database (SQLite in tests) but **zero** HTTP involved — because it only depends on a repository object, which is trivial to point at any database. That's dependency injection paying for itself, not just a buzzword.

---

## Part 4 — The Data Model, Explained Column by Column

There is exactly **one table**, `short_urls` (`app/models/short_url.py`). One table is enough because creation, redirection, and metadata all read and write the same row — there's no per-user ownership or other relational data required by the spec, so adding more tables would be premature complexity.

| Column | Type | Why |
|---|---|---|
| `id` | integer, auto-increment | A simple internal primary key. Never exposed to clients — they only ever see `code`. |
| `code` | string, **unique + indexed** | The short code itself (either random or a custom alias). This is the single most important column: the unique index is what makes concurrent creation safe (Part 6), and the index is what makes the redirect lookup fast. |
| `original_url` | string (up to 2048 chars) | The long URL to redirect to. |
| `is_custom_alias` | boolean | `True` if the client requested this exact code, `False` if it was randomly generated. Purely informational — returned in responses so a client can tell which kind of link it created. |
| `access_count` | integer, default 0 | How many times this link has been redirected through. Only ever changed via one atomic SQL statement (Part 6) — never read into Python, modified, and written back. |
| `created_at` | timestamp with time zone | Set by the database itself (`server_default=func.now()`), not the application clock — so it's consistent even if the app server's clock is wrong. |
| `expires_at` | timestamp with time zone, nullable | `NULL` means "never expires." If set and in the past, the redirect endpoint treats the link as gone (`410 Gone`) even though the row still physically exists. |

**Why is there no `updated_at`?** Nothing about a `short_urls` row is ever mutated except `access_count`, and that's an operational counter, not "the record changed" in a way worth timestamping — so it wasn't added, to keep the schema minimal.

**Why store `expires_at` as an absolute timestamp rather than, say, a TTL duration?** An absolute timestamp is unambiguous and cheap to check (`expires_at < now()`), and it means the expiration moment is fixed at creation time — it doesn't silently change if the server's clock or timezone configuration changes later.

---

## Part 5 — Complete Request Flows (the part interviewers dig into the most)

### 5.1 `POST /api/v1/urls` — Creating a short URL

Say a client sends:
```json
{ "url": "https://example.com/some/very/long/path", "custom_alias": "my-page" }
```

Step by step, in the order the code actually runs:

1. **Uvicorn** receives the HTTP request and hands it to the FastAPI app (`app/main.py`).
2. **`RequestLoggingMiddleware.dispatch`** (`app/api/middleware.py`) runs first: it generates a `request_id` and starts a timer, then lets the actual route run.
3. **FastAPI routing** matches `POST /api/v1/urls` to `create_short_url` in `app/api/routes/urls.py`.
4. **Pydantic validation** happens automatically before your function body runs: the JSON body is parsed into a `CreateShortUrlRequest` (`app/schemas/short_url.py`). This checks that `url` looks like a real URL, and — if `custom_alias` was supplied — that it's 3–32 characters, only contains letters/digits/`-`/`_`, and isn't a reserved word like `health` or `docs`. Any of these failing means FastAPI returns `422` immediately; your route code never even runs.
5. **Dependency injection resolves `service`**: FastAPI walks the chain in `app/api/deps.py` — `get_db()` opens a database session, `get_url_repository(db)` wraps it in a `UrlRepository`, and `get_url_service(repo, cache)` wraps that in a `UrlService`, injecting the one shared cache instance created at app startup.
6. **The route body runs**: it converts `expires_in_minutes` into an absolute `expires_at` timestamp (if provided), then calls `service.create_short_url(...)`.
7. **Inside `UrlService.create_short_url`** (`app/services/url_service.py`):
   - If a `custom_alias` was given, it tries to insert a row with exactly that code.
   - Otherwise, it generates a random 7-character code and tries to insert a row with that.
8. **Inside `UrlRepository.create`** (`app/repositories/url_repository.py`): builds a `ShortUrl` row and commits it. If the `code` is already taken, the database itself rejects the insert with an `IntegrityError` (this is the collision-handling mechanism — see Part 6).
9. **Back in `UrlService`**:
   - For a **custom alias** collision: catches the `IntegrityError` and raises `AliasConflictError` — a plain Python exception with no HTTP knowledge.
   - For a **random code** collision (astronomically rare): catches it, generates a *new* random code, and tries again (up to 5 times).
10. **Back in the route**, the returned `ShortUrl` row is converted into a `ShortUrlResponse` — including building the full short link by combining the configured `base_url` with the code.
11. **FastAPI serializes** that response as JSON with status `201`.
12. **Control returns through the middleware**, which logs one JSON line (`request_completed`) and stamps the response with an `X-Request-ID` header.

If the alias was already taken, step 9 raises `AliasConflictError` instead, which is caught by the central error handler (Part 5.6) and turned into `409 Conflict`.

### 5.2 `GET /{code}` — The redirect (the hot path)

```mermaid
sequenceDiagram
    participant Client
    participant Route as redirect.py
    participant Service as UrlService
    participant Cache as ShortUrlCache
    participant DB as PostgreSQL

    Client->>Route: GET /abc1234
    Route->>Service: resolve("abc1234")
    Service->>Cache: get("abc1234")
    alt cache hit
        Cache-->>Service: original_url + expires_at
        Service->>Service: check expiration (in Python, no DB call)
        Service->>DB: UPDATE access_count = access_count + 1
    else cache miss
        Cache-->>Service: nothing
        Service->>DB: SELECT * WHERE code = 'abc1234'
        DB-->>Service: row
        Service->>Service: check expiration
        Service->>DB: UPDATE access_count = access_count + 1
        Service->>Cache: set("abc1234", original_url, expires_at)
    end
    Service-->>Route: original_url
    Route-->>Client: 302 Found, Location: original_url
```

In plain English:

1. The route (`app/api/routes/redirect.py`) just calls `service.resolve(code)` and wraps whatever it gets back in a redirect response.
2. `UrlService.resolve` checks the in-process cache **first**. If the code is cached, it skips the database read entirely for the lookup — but it still runs the atomic `UPDATE` to bump `access_count`, because a cache hit must never mean "this visit doesn't count."
3. If the cached entry's own `expires_at` has passed, the entry is evicted from the cache and the request is rejected with `410 Gone` — no database read even needed to know that.
4. If it's not cached, `UrlRepository.get_by_code` reads the row, the service checks expiration, increments the count, **and then populates the cache** so the next hit is a cache hit.
5. If the code doesn't exist at all, `ShortUrlNotFoundError` is raised → `404`.
6. Finally, `RedirectResponse(url=original_url, status_code=302)` is returned.

**Why `302 Found` and not `301 Moved Permanently`?** Browsers cache a `301` forever — the very next time the same user clicks the link, their browser wouldn't even ask the server, and `access_count` would silently stop reflecting real traffic. `302` means every single click reaches the server and gets counted, at the small cost of one extra round trip compared to a browser-cached `301`.

**Why does the redirect route return just an `original_url` string from the service instead of the whole database row?** Because that's all a cache hit can cheaply provide, and it's all the redirect response actually needs. The metadata endpoint (below) is the one that returns everything else.

### 5.3 `GET /api/v1/urls/{code}` — Metadata

1. `UrlService.get_metadata(code)` looks the code up directly in the database (this endpoint deliberately does **not** use the cache, since metadata should always be fresh — it's a low-traffic endpoint compared to the redirect).
2. If the code doesn't exist, `404`.
3. If it exists — even if it's expired — the metadata is returned: original URL, creation time, access count, and expiration time.

**Why does metadata still work for an expired link?** This is a documented assumption: expiration only affects whether a link *redirects*, not whether you can look up historical facts about it. A link that expired yesterday still "happened," and its access count is still real information.

### 5.4 `GET /health` and `GET /ready`

- **`/health`** (`app/api/routes/health.py`) always returns `{"status": "ok"}` with **zero dependencies checked**. This answers "is this process alive," nothing more — used by an orchestrator as a *liveness* probe: if it fails, restart the container.
- **`/ready`** runs `SELECT 1` against the database. If that fails, it returns `503`. This answers "can this process actually serve real traffic right now" — used as a *readiness* probe: if it fails, a load balancer should stop sending traffic here *without* restarting the process (restarting wouldn't fix a database outage).
- **Why two separate endpoints?** If they were combined and the database had a brief blip, an orchestrator would kill and restart every replica simultaneously — far more disruptive than just routing around them for a few seconds while the database recovers.

### 5.5 Error Flows — how every kind of failure becomes an HTTP response

All exception-to-HTTP mapping happens in exactly one place: `app/api/error_handlers.py::register_exception_handlers`.

| Raised where | Exception | HTTP response |
|---|---|---|
| `UrlService` | `AliasConflictError` | `409 Conflict` |
| `UrlService` | `ShortUrlNotFoundError` | `404 Not Found` |
| `UrlService` | `ShortUrlExpiredError` | `410 Gone` |
| `UrlService` | `CodeGenerationExhaustedError` (couldn't find a free random code after 5 tries) | `503 Service Unavailable` (also logged as an error — this should basically never happen) |
| Pydantic, before your route runs | `RequestValidationError` | `422 Unprocessable Entity` |
| `/ready`, explicitly | database unreachable | `503 Service Unavailable` |
| Anything else (a genuine bug) | any other `Exception` | `500 Internal Server Error`, generic message only — the real error and stack trace go to the logs, never to the client |

**Why one central place instead of `try/except` in every route?** Consistency (every error looks the same shape to a client) and safety — you can't forget to handle a case in some route, because the catch-all `Exception` handler is the safety net underneath everything.

---

## Part 6 — Concurrency Deep Dive (the most "senior" part of this codebase)

This is the part most worth being able to explain from first principles, because the spec explicitly calls out "handle race conditions or collisions cleanly" and "thread-safe database/memory updates."

### 6.1 The custom-alias race

**The problem:** two different clients both try to create a short URL with the custom alias `"launch"` at almost the exact same instant. Only one of them should succeed.

**The naive (wrong) fix:** check if the alias exists first, and only insert if it doesn't:
```python
if repo.get_by_code("launch") is None:
    repo.create(code="launch", ...)
```
This is a classic **check-then-act race condition**. Both requests can run the `get_by_code` check, both see "doesn't exist yet," and both proceed to insert — resulting in either a crash or, worse, two different URLs silently coexisting under one code (whichever one committed last would "win" unpredictably).

**The actual fix used here:** don't check first at all. Just try to insert, and let the database's own **unique index on `code`** be the referee:
```python
short_url = ShortUrl(code=code, ...)
db.add(short_url)
db.commit()   # <- the database itself rejects a duplicate `code` here
```
If two inserts for the same code are committed concurrently, the database guarantees that exactly one of them succeeds — the other raises `IntegrityError`. `UrlService` catches that error and turns it into `AliasConflictError` → `409 Conflict`. There is no window of time where both requests can believe they succeeded, because the guarantee comes from the database engine itself, not from anything our Python code coordinates.

**Why is this proven, not just claimed?** `tests/test_redirect.py::test_concurrent_requests_for_same_alias_only_one_succeeds` actually fires two real HTTP requests at the same time (via `ThreadPoolExecutor`), each using its own real database connection (not a mock), and asserts one gets `201` and the other gets `409`. This is explained further in Part 9.

### 6.2 The access-count race

**The problem:** a popular link gets redirected through hundreds of times a second. `access_count` must not lose increments.

**The naive (wrong) fix:** read the current count, add one in Python, write it back:
```python
row = repo.get_by_code(code)
row.access_count = row.access_count + 1   # <- race condition
db.commit()
```
If two redirects run this at the same time, both might read `access_count = 5`, both compute `6`, and both write `6` — one increment is silently lost.

**The actual fix used here** (`UrlRepository.increment_access_count`):
```python
stmt = (
    update(ShortUrl)
    .where(ShortUrl.code == code)
    .values(access_count=ShortUrl.access_count + 1)
)
db.execute(stmt)
```
This becomes one SQL statement — `UPDATE short_urls SET access_count = access_count + 1 WHERE code = ...` — and the addition happens **inside the database**, not in Python. The database guarantees this whole read-modify-write cycle is atomic per row, so no matter how many redirects happen at the exact same moment, every single one of them is counted.

### 6.3 Why this holds even with multiple app instances (not just multiple threads)

Both fixes above rely entirely on guarantees the *database* makes, not on anything in the Python process (like a `threading.Lock`). That's a deliberate and important distinction: an in-process lock would only protect against two threads *inside the same process* racing each other — it would do nothing if you ran two separate copies of this app (e.g., behind a load balancer) and they raced each other. Because the real guarantee lives in Postgres, this system is correct **whether it's one process or ten.**

---

## Part 7 — Caching Deep Dive

`ShortUrlCache` (`app/services/cache.py`) wraps `cachetools.TTLCache` — a dictionary-like object that automatically forgets entries after a configurable number of seconds.

**What's cached:** `code -> (original_url, expires_at)`. Nothing else. This mapping is immutable once a `ShortUrl` row is created (the URL never changes for a given code), so it's always safe to cache — there's no "stale write" problem to worry about.

**Where it lives:** one instance is created when the app starts (`app/main.py`, stored on `app.state.short_url_cache`) and shared by every request through FastAPI's dependency injection (`app/api/deps.py::get_short_url_cache`). This matters: if a new cache were built on every request, caching would do nothing at all — the whole point is that request #2 benefits from what request #1 already looked up.

**What a cache hit skips, and what it doesn't:**
- **Skips:** the `SELECT` query to read the row from Postgres.
- **Does NOT skip:** the atomic `UPDATE` to increment `access_count`. This is the detail that's easy to get wrong — a cache is a read optimization, and "how many times was this clicked" is a write that must never be skipped just because the read was served from memory.
- **Does NOT skip:** the expiration check. The cached entry carries its own `expires_at`, captured at the moment it was cached, so an expired link still gets rejected without needing a database round trip to find that out.

**Proven by tests, not just described:** `tests/test_url_service_caching.py` wraps a real repository in a spy (`unittest.mock.MagicMock(wraps=...)`) and asserts that after the first `resolve()` call, `repository.get_by_code` is called exactly once even after three more `resolve()` calls for the same code — while `repository.increment_access_count` is called on *every single* call. That's the cache behavior proven mechanically, not just claimed in a comment.

**A real bug this project actually hit (good interview story):** `ShortUrlCache` originally had a `__len__` method added purely for convenience (so `len(cache)` works in tests). This silently broke `UrlService.__init__`, which had:
```python
self._cache = cache or ShortUrlCache(...)
```
In Python, `or` falls back to the right-hand side if the left-hand side is "falsy" — and an object with `__len__() == 0` (an empty cache) *is* falsy. So a freshly created, valid-but-empty cache passed in explicitly was silently discarded and replaced with a brand new one. A dedicated test (`test_custom_cache_instance_is_used_when_provided`) caught this immediately — the fix was changing the check to an explicit `cache if cache is not None else ShortUrlCache(...)`. This is worth telling in an interview: it shows the tests actually caught a real bug, not just padded a coverage number.

---

## Part 8 — Design Decisions & Trade-offs (the "why" table)

| Decision | Alternative(s) considered | Why this was chosen | Honest trade-off |
|---|---|---|---|
| Random base62 codes + DB unique constraint | Base62-encode the auto-increment `id` | Encoded sequential IDs are guessable/enumerable and leak how many links exist — an information-disclosure risk for a public service | A (bounded, extremely rare) retry loop on collision, instead of a guaranteed-unique-by-construction code |
| In-process TTL cache | Redis | Zero extra infrastructure; satisfies "basic caching" directly | Doesn't share cache state across multiple app instances — documented scaling path is swapping the internals behind the same interface |
| Atomic SQL `UPDATE` for counters | Read-modify-write in Python, or an in-process lock | Correct even across multiple app instances, not just multiple threads in one process | None really — this is strictly better and no more code |
| `302` redirect | `301` redirect | Keeps every hit measurable (counts stay accurate) | One extra round trip per redirect vs. a browser-cached `301` |
| One table, no relationships | Separate "clicks" table for analytics | The spec only asks for a running count, not per-click analytics | Can't answer "when exactly was this clicked" — only "how many times total" |
| No background worker | A queue + worker, like a batch system | Every operation here is fast and synchronous — there's no slow work to defer | N/A — introducing a worker would have been unjustified complexity |
| Repository pattern (`UrlRepository`) | Services talking to the ORM directly | Isolates all SQL in one testable, swappable place | One extra layer/file vs. the absolute minimum |

---

## Part 9 — Testing Strategy Explained

**The numbers:** 43 tests, ~98% line coverage, runs in well under a second, zero external services needed to run `pytest`.

**Why SQLite in-memory instead of real Postgres for most tests?** Speed and simplicity — anyone can clone this repo and run `make test` with nothing installed except Python, no Docker daemon required. SQLite is close enough to Postgres for almost everything tested here (unique constraints, basic SQL), with one important exception discussed next.

**The one place SQLite needed special handling: the true concurrency test.** By default, an in-memory SQLite database used in tests (`tests/conftest.py`'s `db_engine` fixture) shares a *single physical connection* across all sessions (via SQLAlchemy's `StaticPool`) — this is normally fine, but it means two "concurrent" threads sharing that one connection would actually corrupt each other's transactions rather than behaving like two independent database clients. For the one test that needs genuine concurrent, independent connections (`test_concurrent_requests_for_same_alias_only_one_succeeds`), a separate fixture (`concurrent_client`) was built using a **file-based** SQLite database with a real connection pool (`NullPool` — a fresh connection every time), so two threads really do race against the database, not against each other's Python objects. This was found and fixed during development after the naive shared-connection version produced a confusing, flaky-looking `InvalidRequestError` under load — a good story for "how did you actually verify concurrency safety" (Part 15).

**How the fixtures work** (`tests/conftest.py`):
- `db_engine` — an in-memory SQLite engine with `StaticPool`, tables created fresh per test.
- `db_session` — a plain session bound to that engine, used by repository/service-level tests with no HTTP involved.
- `app` / `client` — a FastAPI app with `get_db` dependency-overridden to point at the test database, wrapped in a `TestClient`.
- `concurrent_client` — the special file-based-DB client described above, used only for the real concurrency test.

**What's covered, mapped to the actual test files:**
- `test_code_generator.py` — the random code generator produces the right length, the right alphabet, and genuinely different codes across calls.
- `test_url_repository.py` — the SQL layer directly: create + fetch, duplicate code raises `IntegrityError`, repeated atomic increments land on the exact right total.
- `test_url_service.py` — business rules in isolation: generated-code happy path, custom alias happy path, duplicate alias conflict, generation-exhausted after N collisions (using a monkeypatched generator that always collides), expired-link rejection, metadata still available after expiry.
- `test_cache.py` — the cache wrapper alone: set/get, missing key, invalidate, TTL expiry (using an injectable fake clock so this is instant and deterministic, not a real `sleep()`), max-size eviction.
- `test_url_service_caching.py` — proves the service actually *uses* the cache correctly: a repeated `resolve()` doesn't re-read the database but does keep incrementing the count, and a cached entry still respects its own expiration.
- `test_api_urls.py` — full HTTP-level tests: create happy path, custom alias, duplicate alias → `409`, invalid URL → `422`, reserved-word alias → `422`, invalid-charset alias → `422`, metadata happy path and `404`.
- `test_redirect.py` — the two integration tests the spec explicitly calls for: a real end-to-end redirect (create → redirect → confirm `302` + `Location` header + access count incremented in the database afterward) and the real concurrent-alias-creation race (Part 6.1).
- `test_health.py` — `/health`, `/ready` when the database is fine, and `/ready` when the database is deliberately broken (`503`).
- `test_error_handling.py` — an unexpected bug in the service layer still returns a generic `500` with no leaked internals, verified with `TestClient(app, raise_server_exceptions=False)` so the actual HTTP response (not a re-raised Python exception) is what gets asserted on.

**Mocking strategy:** mostly none needed — because `UrlService` only depends on a repository object, tests just point it at a real (SQLite) database rather than mocking anything. The one place a mock is used (`test_url_service_caching.py`) is a `MagicMock(wraps=repo)` — a "spy" that still delegates to the real repository underneath, used purely to count how many times a method was called, not to fake its behavior.

---

## Part 10 — Automation: Docker, Compose, Makefile, CI Explained

### `Dockerfile`

One image, `python:3.12-slim` base, used for **two roles** depending on the command it's launched with: `uvicorn ...` for the API, `alembic upgrade head` for the one-shot migration job. One image instead of two guarantees both roles always run identical application code. It:
1. Installs `curl` (only so the container's healthcheck can call `/health`).
2. Copies `pyproject.toml`, `app/`, `alembic/`, `alembic.ini` and runs `pip install .`.
3. Creates and switches to a non-root user (`appuser`, uid 1000) — a basic container-security practice.
4. Default `CMD` runs the API; `docker-compose.yml` overrides this for the migration container.

### `docker-compose.yml`

Three services:
- **`db`** — `postgres:16-alpine`, with a `pg_isready` healthcheck so dependent services know when it's actually ready, not just "container started."
- **`migrate`** — runs `alembic upgrade head` once and exits. Waits for `db` to be healthy first.
- **`api`** — waits for both `db` (healthy) and `migrate` (**exited with code 0**, not just started) before starting. Has its own `curl -f http://localhost:8000/health` healthcheck.

**Why a separate `migrate` step instead of running migrations from the API's own startup code?** Running migrations automatically on every app startup is risky once you have more than one API replica — you don't want several copies racing to apply the same migration at once. A single, separate, one-shot job that must succeed before anything else starts is the safe pattern.

**How this demonstrates horizontal scaling concretely:** `docker compose up --scale api=3` runs three API containers safely, with zero code changes — correctness comes from the database (Part 6), not from anything the app instance remembers.

### `Makefile`

A thin, memorable wrapper: `make install`, `make lint`, `make test`, `make test-cov`, `make run`, `make migrate`, `make migration m="..."`, `make up`, `make down`, `make logs`, `make clean`. It auto-detects whether a `.venv` exists so the same commands work whether you've activated a virtualenv or not, and work unmodified in CI.

### `.github/workflows/ci.yml`

Triggers on every push to `main` and every pull request. Steps: checkout → set up Python 3.12 → `pip install -e ".[dev]"` → `ruff check .` (lint) → `pytest --cov=app --cov-report=term-missing` (test) → `docker build` (proves the image still builds). Any step failing stops the pipeline — that's what makes a CI check "red."

---

## Part 11 — Operational Excellence: Logging, Config, Health

### Logging (`app/core/logging.py`)

A small custom `logging.Formatter` (`JsonFormatter`) turns every log line into one JSON object: `timestamp`, `level`, `logger`, `message`, plus anything passed via `extra={...}` merged in automatically. If logged from an `except` block via `logger.exception(...)`, the full traceback is included. Written by hand (about 40 lines) instead of adding a dependency — a "don't over-engineer" call for something this small.

### Request logging (`app/api/middleware.py`)

Every HTTP request produces exactly one structured log line (`request_completed` or `request_failed`) with a `request_id`, `method`, `path`, `status_code`, and `duration_ms`. The same `request_id` is echoed back as an `X-Request-ID` response header — so if a client reports "my request failed," you can find its exact log line instantly instead of guessing by timestamp.

### Configuration (`app/core/config.py`)

One `Settings` class (Pydantic `BaseSettings`) is the single source of truth for every tunable value — nothing is hardcoded elsewhere. It reads from environment variables (falling back to a local `.env` file, falling back to sensible defaults written in the class itself). `get_settings()` is cached so parsing only happens once per process. The full variable list is documented in `.env.example`.

### Health — see Part 5.4.

### Metrics (documented, not implemented — say this proactively)

There's no `/metrics` endpoint. If asked to add real metrics, the plan is concrete because the data mostly already exists:
- **Request count / latency / error rate** — a histogram wrapping the exact same measurement `RequestLoggingMiddleware` already takes, labeled by `method`/`path`/`status_code`.
- **Cache hit rate** — a counter incremented at the two points `UrlService.resolve` already branches on (cache hit vs. miss).
- **Redirect volume per code** — already tracked as `access_count` in the database; would just need to be exported/aggregated.

---

## Part 12 — Security Review

| Concern | Status | Detail |
|---|---|---|
| SQL injection | Mitigated | Every query goes through SQLAlchemy's query builder — no raw string-interpolated SQL anywhere. |
| Input validation | Mitigated | Pydantic validates the URL shape and alias charset/length/reserved-words before any business logic runs. |
| Secrets management | Mitigated | No secrets hardcoded; `DATABASE_URL` etc. come from environment variables (`.env` is gitignored). |
| Non-root container | Mitigated | `Dockerfile` creates and switches to `appuser` (uid 1000) before `CMD`. |
| Information disclosure on error | Mitigated | The catch-all exception handler never returns exception text/stack traces to the client — only a generic message; full detail goes to logs only. |
| Guessable/enumerable codes | Mitigated | Codes are generated with `secrets.choice` (a cryptographically secure random generator, not `random`), since a code is effectively a bearer token for a URL. |
| Authentication | **Not implemented** | This is a public shortener by design — anyone can create or view links. Out of scope for this exercise. |
| Rate limiting | **Not implemented** | Nothing currently caps how many links one client can create per minute. Would add a per-IP token-bucket limiter at the middleware layer if required — the single biggest real gap, called out explicitly rather than hidden. |
| Dependency scanning | Not configured | No `pip-audit`/Dependabot in this exercise; would add to CI for a real deployment. |

Being able to state plainly "here's what's covered, here's what's explicitly out of scope and why, here's exactly where I'd add it" reads as stronger engineering judgment than pretending a small exercise has enterprise-grade security.

---

## Part 13 — Scalability Deep Dive

**What's already stateless and horizontally scalable, today, with zero code changes:** run N copies of the API behind a load balancer. Correctness (Part 6) comes entirely from the database, not from anything an individual app instance remembers — the only thing that changes with more instances is that the shared in-process cache becomes less effective per-instance (Part 7's documented trade-off).

**Current bottlenecks, in order of what would bite first as load grows:**
1. **Cache effectiveness drops as you add more app instances** (each has its own cache) — mitigated by swapping to Redis behind the same interface.
2. **Postgres connection count** — each app instance holds its own connection pool (`pool_size=5, max_overflow=10`); too many replicas can exhaust Postgres's own connection limit. Mitigation: a connection pooler like PgBouncer in front of Postgres.
3. **A single Postgres instance** for both reads and writes. Mitigation: read replicas for the metadata/redirect-lookup paths, since creation and access-count increments are the only operations that must hit a primary.

**Connection pooling detail worth citing exactly:** `app/database/session.py` sets `pool_pre_ping=True`, meaning every checked-out connection is pinged before use, so a connection that went stale (e.g., Postgres restarted) is transparently replaced instead of surfacing as a confusing mid-request error.

**Future scaling path, in order:**
1. Swap the in-process cache for Redis — addresses the cache-effectiveness bottleneck first, since it's the cheapest and most impactful change.
2. Add PgBouncer — addresses the connection-count ceiling.
3. Add read replicas for redirect/metadata lookups if write volume (creation, access-count increments) ever needs to be isolated from read volume.

---

## Part 14 — Glossary (say these correctly, confidently)

- **Race condition** — a bug that only happens because two things happen at almost the same time in an unpredictable order. The custom-alias creation race (Part 6.1) is a textbook example.
- **Atomic** — an operation that either completes entirely or doesn't happen at all, with no way for another operation to see it "half-done." The `access_count` increment (Part 6.2) is atomic because it's one SQL statement evaluated entirely by the database.
- **Idempotent** — doing something twice has the same effect as doing it once. Not heavily used in this project, but worth knowing: `get_metadata` is naturally idempotent (reading never changes anything).
- **Liveness vs. readiness probe** — liveness answers "should this process be restarted?"; readiness answers "should traffic be routed here right now?" (`/health` vs `/ready`, Part 5.4).
- **Dependency injection (DI)** — supplying an object's dependencies (e.g., a database session, a repository) from the outside rather than having it construct them itself. `app/api/deps.py` is FastAPI's `Depends()`-based DI wiring.
- **ORM (Object-Relational Mapper)** — a library (SQLAlchemy here) that lets you work with database rows as Python objects (`ShortUrl`) instead of writing raw SQL by hand.
- **Migration (Alembic)** — a versioned, scripted change to the database schema, tracked in source control, applied consistently across environments.
- **TTL (Time To Live)** — how long a cached entry (or, separately, a short URL itself) stays valid before it's considered expired.
- **Structured logging** — logging in a consistent, machine-parseable format (JSON here) instead of free-form text.
- **Horizontal scaling** — handling more load by running more copies of a stateless process, instead of making one instance bigger.

---

## Part 15 — Interview Question Bank (with model answers grounded in this exact code)

### Architecture & design

**Q: Walk me through what happens when a client creates a short URL.**
A: Give the Part 5.1 walkthrough — validation → dependency injection resolves the service → `UrlService.create_short_url` either tries the requested alias or generates a random code → `UrlRepository.create` inserts the row, relying on the database's unique constraint to arbitrate any race → `201` with the short link, or `409` if the alias was already taken.

**Q: Why didn't you use Redis for caching from the start?**
A: Zero extra infrastructure for a "basic caching" requirement, and the cache wrapper is written behind a small interface (`get`/`set`/`invalidate`) specifically so it could be swapped for Redis later without touching `UrlService`. State the trade-off unprompted: a fleet of app instances would each have their own separate, cold cache.

**Q: Why no background worker, unlike a typical "batch processing" system?**
A: Every operation here — create, redirect, read metadata — is fast and synchronous. There's no slow work to defer to a separate process, so adding one would be unjustified complexity.

**Q: What would you do differently if you had another day?**
A: Rate limiting on the create endpoint (the single biggest real gap), swapping the cache for Redis, and deploying with a proper domain + TLS in front of it instead of a raw IP.

### Concurrency

**Q: Two clients request the same custom alias at the same instant. Walk me through exactly what happens.**
A: Give the Part 6.1 explanation: both requests attempt an `INSERT` with the same `code`. The database's unique index allows exactly one to succeed; the other gets an `IntegrityError`, which `UrlService` translates into `AliasConflictError` → `409`. There's no window where a "check first, then insert" race could let both through, because there's no check — just an insert and a database-level guarantee.

**Q: Why not just use a Python `threading.Lock` around the alias check?**
A: A lock only protects against two threads *in the same process*. It does nothing if you run two separate copies of the app. The database's unique constraint is a guarantee at the data layer itself, so it holds regardless of how many app processes exist.

**Q: How do you know the access-count increment can't lose updates under load?**
A: It's a single `UPDATE ... SET access_count = access_count + 1` statement — the addition happens inside the database engine as one atomic operation, never read into Python and written back.

**Q: How did you actually verify the concurrency guarantee, not just claim it?**
A: `tests/test_redirect.py::test_concurrent_requests_for_same_alias_only_one_succeeds` fires two real HTTP requests at the same time using a thread pool, each against a genuinely independent database connection (a special fixture using a file-based SQLite database with its own connection pool, not the shared-connection fixture used by other tests), and asserts exactly one `201` and one `409` come back. Mention the bug this caught during development (Part 9) — that's a strong signal of real, not just theoretical, verification.

### Data & correctness

**Q: Why is `code` unique but nothing else in the table has special constraints?**
A: `code` is the only column ever looked up by, and it's the only column where two different rows must never collide — everything else (URL, timestamps, counts) has no uniqueness requirement.

**Q: What happens to a link after it expires — does it get deleted?**
A: No — the row stays in the database forever. Expiration is enforced only at redirect time (`410 Gone`); metadata remains readable, which is a documented assumption (Part 5.3).

### Testing

**Q: How is the cache behavior actually proven, not just implemented?**
A: `test_url_service_caching.py` wraps a real repository in a spy and asserts the exact call counts: one database read no matter how many times you resolve the same code, but an increment call every single time.

**Q: What's the trickiest thing about testing concurrency, and how did you solve it?**
A: In-memory SQLite (used for speed in most tests) shares one physical connection across all sessions by default, which makes "concurrent" threads corrupt each other's transactions instead of behaving like independent clients. The fix was a dedicated fixture using a file-based SQLite database with a real connection pool, giving each thread its own genuine connection.

**Q: What's not covered by your tests?**
A: The `CodeGenerationExhaustedError` path (giving up after 5 straight random-code collisions) isn't exercised — forcing that in a test isn't worth the complexity for a roughly 1-in-62^7 real-world event. Say this before being asked.

### Failure handling & reliability

**Q: What happens if the database is unreachable?**
A: `/ready` returns `503` (checked via `SELECT 1`), so a load balancer stops routing traffic here; `/health` still returns `200` since the process itself is fine and might recover once the database comes back — no need to kill and restart it.

**Q: What happens if something raises an exception your code didn't anticipate?**
A: The catch-all handler in `app/api/error_handlers.py` returns a generic `500` with no leaked details, while logging the full exception server-side. Proven by a dedicated test that asserts the exact string of the real error (e.g., "boom") never appears in the client-visible response.

### Security

**Q: Is this safe against SQL injection?**
A: Yes — every query goes through SQLAlchemy's query builder with bound parameters; there's no string-interpolated SQL anywhere in the codebase.

**Q: What's missing from a security standpoint?**
A: No authentication (by design — public shortener), and no rate limiting yet, which is the most concrete, immediate gap: nothing currently stops one client from creating unlimited links.

### Operational / DevOps

**Q: How would you deploy this?**
A: One Docker image, two roles via command override (API vs. one-shot migration); `docker-compose.yml` wires `db` → `migrate` → `api` with health-based startup ordering, ready to run on any VM with Docker installed.

**Q: How do you debug a specific failed request in production?**
A: Every request logs one line with a `request_id`, also returned as the `X-Request-ID` response header — grep the logs for that exact ID to get method, path, status, and latency instantly.

---

## Part 16 — Curveball / "Gotcha" Questions

**Q: "Your cache stores `expires_at` per entry, but the cache itself also has a TTL. What if those two disagree?"**
A: They're independent and both checked. The cache's own TTL (`cache_ttl_seconds`, default 300s) just controls how long an entry stays in memory before it's evicted and the next lookup goes back to the database — it's a performance knob, not a correctness mechanism. The link's *own* `expires_at`, captured at cache-set time, is what's actually checked for correctness on every access, cached or not (Part 7). So a cached entry can never serve a link past its real expiration, even if the cache's own TTL hasn't elapsed yet.

**Q: "What if someone creates millions of short URLs — does random code generation start colliding constantly?"**
A: At 7 characters of base62 (`62^7`, about 3.5 trillion possibilities), collisions stay vanishingly rare even at millions of rows — this is basic birthday-paradox math, and the retry loop (up to 5 attempts) is a safety net for the rare case, not the primary defense.

**Q: "Why does `create_short_url` accept `expires_at` as an absolute datetime instead of the `expires_in_minutes` from the request?"**
A: Separation of concerns — the API schema (`CreateShortUrlRequest`) speaks in terms convenient for a client ("expires in 60 minutes"), but the service and database layers want an unambiguous absolute point in time. Converting at the route layer (`app/api/routes/urls.py`) keeps that translation in exactly one place.

**Q: "Isn't checking the cache before checking if the code even exists a bit backwards?"**
A: No — the cache is only ever populated with codes that were confirmed to exist (and not expired) at the time they were cached (Part 7). A cache hit means "we already know this is valid," so it's correct to trust it without re-checking existence.

---

## Part 17 — Known Limitations (say these proactively — it builds trust)

1. **No rate limiting** — a client could create unlimited short URLs. The most concrete real gap; fix is a per-IP token bucket at the middleware layer (Part 12).
2. **Cache doesn't share state across multiple app instances** — each instance has its own in-memory cache. Fix: swap to Redis behind the existing `get`/`set`/`invalidate` interface (Part 7).
3. **No metrics endpoint** — documented, not implemented (Part 11).
4. **No authentication/authorization** — explicitly out of scope for a public shortener (Part 12).
5. **`CodeGenerationExhaustedError` path isn't exercised by tests** — forcing 5 consecutive random collisions isn't worth the test complexity for a near-impossible event (Part 9).

Volunteering this list unprompted, with a clear one-line fix for each, reads as stronger engineering judgment than waiting for the interviewer to find them.

---

## Part 18 — One-Page Cheat Sheet (last-minute review)

- **What it is:** create a short URL (random code or custom alias) → `201` immediately → visiting the short URL redirects (`302`) to the original and counts the visit → metadata endpoint shows creation time + access count.
- **One process, one database, no worker:** everything is fast and synchronous, so there's nothing to hand off to a background process (unlike a batch system).
- **Collision handling:** the database's unique index on `code` is the referee — insert and let it fail, don't check-then-act.
- **Access counts:** one atomic `UPDATE ... SET access_count = access_count + 1`, never read-modify-write in Python.
- **Caching:** in-process TTL cache in front of the redirect's database read; cache hits still increment the count and still respect the link's own expiration.
- **Layering:** routes (thin) → services (business rules) → repository (all SQL) → models (table shape).
- **Errors:** one central handler maps domain exceptions to `409`/`404`/`410`/`503`, Pydantic validation to `422`, and anything else to a generic `500` with full detail only in the logs.
- **Health:** `/health` = am I alive (no DB check); `/ready` = can I serve real traffic (DB check, `503` if not).
- **Tests:** 43 tests, ~98% coverage, in-memory SQLite for speed, a special file-based-DB fixture for the one true concurrency test.
- **Deploy:** one Docker image, two roles (`api`/`migrate`) via command override, wired in `docker-compose.yml` with health-based startup ordering. Actually deployed and verified end-to-end on a real DigitalOcean droplet, including the real concurrency race over the public internet (Part 19).
- **Scale:** stateless API, correctness comes from the database, not from app-level memory — safe to run more copies; the cache is the one thing that doesn't automatically get better with more copies (documented, with a stated fix).
- **Biggest interview trap to avoid:** don't just say "I used a database" — say *why* a unique constraint and an atomic UPDATE are what actually make this safe under concurrency, since that's precisely what the spec is testing for.

---

## Part 19 — Real Cloud Deployment (DigitalOcean)

This section documents an actual, live deployment of this exact codebase to DigitalOcean — not a hypothetical. Everything below (IDs, IP, command output) is real, captured during the deployment. Being able to say "I didn't just design for a cloud VM, I deployed to one and hit it over the public internet" is a strong signal in an interview.

### 19.1 Why this shape (single droplet + Docker Compose)

The original design assumed "deployment to a cloud VM running `docker compose up`" as the simplest production-shaped target for a service this size. This deployment reuses that assumption exactly:

| Option | Why not chosen |
|---|---|
| DigitalOcean App Platform | Would mean re-modeling the 2-service Compose stack (api + migrate, plus a managed DB) as separate App Platform components — more account setup for no interview-relevant benefit here. |
| Managed Kubernetes (DOKS) | Massive overkill for a single-node demo of a two-container service. |
| Single Droplet + Docker Compose (chosen) | Reuses `docker-compose.yml` verbatim, fastest to stand up and tear down. |

### 19.2 Sizing decision

| Slug | RAM | Disk | Price/mo | Verdict |
|---|---|---|---|---|
| `s-1vcpu-512mb-10gb` | 512MB | 10GB | $4 | Rejected — its 10GB disk is below the 25GB minimum required by the `docker-20-04` marketplace image (verified directly: `doctl compute image list --public` reports `min_disk_size: 25` for that image). |
| `s-1vcpu-1gb` (chosen) | 1GB | 25GB | $6 | Smallest size that satisfies the marketplace image's disk minimum; comfortably runs Postgres + the API container (this service has no separate worker process, so it's an even lighter footprint than a producer/worker system would need). |

The `docker-20-04` image ("Docker on Ubuntu 22.04") ships with Docker Engine + the Compose plugin pre-installed, removing a manual install step from the critical path.

### 19.3 Resource segregation

All resources were created inside a brand-new, dedicated DigitalOcean Project, kept separate from every other pre-existing resource in the (shared/team) account used for this deployment:

```bash
doctl projects create \
  --name "urlshortener-interview-demo" \
  --purpose "Interview take-home: URL shortener REST API service" \
  --description "Segregated resources for the URL shortener DigitalOcean deployment" \
  --environment Development
# -> Project ID: 89cbe40d-0208-476b-b763-92374c826d7b

doctl projects resources assign 89cbe40d-0208-476b-b763-92374c826d7b \
  --resource=do:droplet:582219225
```

This is purely organizational, but it means cleanup later is "delete this one project's resources," not hunting for one droplet among many unrelated ones belonging to other people on the same account.

### 19.4 Provisioning commands (as actually run)

```bash
# Droplet: smallest size that satisfies both the app and the Docker image's disk minimum.
doctl compute droplet create urlshortener-interview-demo \
  --region blr1 \
  --size s-1vcpu-1gb \
  --image docker-20-04 \
  --ssh-keys 56642055 \
  --tag-names interview-demo \
  --wait
# -> Droplet ID: 582219225, Public IP: 165.22.217.149, Status: active

# Firewall: only SSH (22) and the API port (8000) are reachable from the internet.
# Postgres's 5432 is NOT opened here -- the firewall is what actually keeps it
# private on a public droplet, even though docker-compose.yml maps it to the
# host for local-dev convenience.
doctl compute firewall create \
  --name "urlshortener-interview-demo-fw" \
  --inbound-rules "protocol:tcp,ports:22,address:0.0.0.0/0,address:::/0 protocol:tcp,ports:8000,address:0.0.0.0/0,address:::/0" \
  --outbound-rules "protocol:tcp,ports:1-65535,address:0.0.0.0/0,address:::/0 protocol:udp,ports:1-65535,address:0.0.0.0/0,address:::/0 protocol:icmp,ports:0,address:0.0.0.0/0,address:::/0" \
  --droplet-ids 582219225
```

### 19.5 Shipping the code and deploying

The project's own git history stayed local/GitHub-only; code was shipped to the droplet with `rsync` over SSH (simpler than setting up deploy keys for a throwaway demo box):

```bash
rsync -avz --delete \
  --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' \
  --exclude '.ruff_cache' --exclude '.specstory' --exclude '.git' \
  --exclude '*.egg-info' --exclude '.coverage' --exclude 'htmlcov' \
  -e "ssh -i ~/.ssh/poc_key" \
  ./ root@165.22.217.149:/root/urlshortener-service/
```

One override was added on the droplet so the `short_url` returned by the API points at the droplet's real public IP instead of `localhost` (the value baked into `docker-compose.yml` for local dev):

```yaml
# docker-compose.override.yml (droplet only, not committed to the repo)
services:
  api:
    environment:
      BASE_URL: http://165.22.217.149:8000
```

Then, on the droplet, the exact same command a developer would run locally:

```bash
ssh -i ~/.ssh/poc_key root@165.22.217.149
cd /root/urlshortener-service
docker compose up --build -d
```

Real result — both services came up in the exact dependency order designed in `docker-compose.yml` (`db` healthy → `migrate` ran and exited 0 → `api` started and became healthy):

```
NAME                         IMAGE                      STATUS                    PORTS
urlshortener-service-api-1   urlshortener-service-api   Up 11 seconds (healthy)   0.0.0.0:8000->8000/tcp
urlshortener-service-db-1    postgres:16-alpine         Up 20 seconds (healthy)   0.0.0.0:5432->5432/tcp

$ docker compose logs migrate --no-log-prefix
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> e72743be510b, initial schema: short_urls
```

### 19.6 End-to-end verification from outside the droplet

Every command below was run from a separate machine against the droplet's public IP over plain HTTP on port 8000 (no VPN, no SSH tunnel) — this proves the firewall, Docker port mapping, and app are all correctly wired together, not just that the containers are running.

**Health, readiness, and request correlation:**

```bash
$ curl -s http://165.22.217.149:8000/health
{"status":"ok"}

$ curl -s http://165.22.217.149:8000/ready
{"status":"ready"}

$ curl -sD - -o /dev/null http://165.22.217.149:8000/health | grep -i x-request-id
x-request-id: bff01cc5-e1a4-4f3a-bc68-55c7ddb57673
```

**Full create -> redirect -> metadata lifecycle, with the cache proven via the access count:**

```bash
$ curl -s -X POST http://165.22.217.149:8000/api/v1/urls \
    -H 'Content-Type: application/json' \
    -d '{"url": "https://example.com/some/very/long/path/for-do-e2e-test"}'
{"code":"b2Hcsx7","short_url":"http://165.22.217.149:8000/b2Hcsx7", ...}

$ curl -sD - -o /dev/null http://165.22.217.149:8000/b2Hcsx7 | grep -i HTTP   # -> 302 (DB read + cache populated)
$ curl -sD - -o /dev/null http://165.22.217.149:8000/b2Hcsx7 | grep -i HTTP   # -> 302 (cache hit)

$ curl -s http://165.22.217.149:8000/api/v1/urls/b2Hcsx7
{"code":"b2Hcsx7", ..., "access_count":2, ...}
```

`access_count: 2` after exactly two redirects — including the second one, which was served from the in-process cache — is the concrete proof that a cache hit still counts as a real visit (Part 7).

**Error paths, all verified live:**

```bash
$ curl -s -X POST .../api/v1/urls -d '{"url":"...","custom_alias":"do-e2e-demo"}'      # -> 201
$ curl -s -X POST .../api/v1/urls -d '{"url":"...","custom_alias":"do-e2e-demo"}'      # -> 409 {"detail":"Alias 'do-e2e-demo' is already in use"}
$ curl -s .../api/v1/urls/doesnotexist123                                              # -> 404 {"detail":"Short URL 'doesnotexist123' was not found"}
$ curl -s -X POST .../api/v1/urls -d '{"url":"not-a-valid-url"}'                        # -> 422 (invalid URL)
$ curl -s -X POST .../api/v1/urls -d '{"url":"...","custom_alias":"health"}'            # -> 422 (reserved word)
```

**Expiration, verified with a real clock, not a mocked one:**

```bash
$ curl -s -X POST .../api/v1/urls -d '{"url":"...","custom_alias":"do-e2e-expiring","expires_in_minutes":1}'
{"code":"do-e2e-expiring", ..., "expires_at":"2026-07-04T09:13:14.323050Z"}

$ curl -s -o /dev/null -w "%{http_code}\n" http://165.22.217.149:8000/do-e2e-expiring   # -> 302 (immediately)
# ... waited 65 real seconds ...
$ curl -s http://165.22.217.149:8000/do-e2e-expiring                                    # -> 410 {"detail":"Short URL 'do-e2e-expiring' has expired"}
$ curl -s http://165.22.217.149:8000/api/v1/urls/do-e2e-expiring                        # -> 200, still readable, access_count:1
```

**The real concurrency race (Part 6.1), fired against the live server over real network latency, not a local test client:**

```bash
$ for i in 1 2; do
    curl -s -X POST http://165.22.217.149:8000/api/v1/urls \
      -d '{"url": "https://example.com/race-target", "custom_alias": "do-e2e-race"}' &
  done; wait
req2: HTTP 201
req1: HTTP 409
```

The droplet's own structured JSON logs independently confirm the same story server-side (`docker compose logs api`):

```
{"message": "request_completed", "method": "POST", "path": "/api/v1/urls", "status_code": 201, ...}
{"logger": "app.url_service", "message": "alias_conflict", "alias": "do-e2e-race"}
{"message": "request_completed", "method": "POST", "path": "/api/v1/urls", "status_code": 409, ...}
```

This is the same insert-and-let-the-unique-index-decide flow described in Part 6.1, now proven against a real Postgres instance on a real cloud VM, racing two genuinely concurrent HTTP requests over the public internet — not two threads sharing one in-memory test database.

### 19.7 Trade-offs and teardown (documented, not executed)

- **No domain/TLS**: verification used plain HTTP on the droplet's public IP:8000. Out of scope for this pass since the goal was proving the deployment and app logic work, not standing up production-grade edge infrastructure. A real production rollout would put a domain + a reverse proxy (Caddy/nginx with Let's Encrypt) or a DigitalOcean Load Balancer in front of `api`, terminating TLS before traffic reaches the container.
- **The droplet is intentionally left running** after this verification so it can be used for a live demo. It costs about $6/month while running.
- **Teardown, when needed**, is a single project-scoped cleanup (not run here):

```bash
doctl compute droplet delete urlshortener-interview-demo --force
doctl compute firewall delete 251226ac-c901-4120-affb-5fd7a4eb5ca0 --force
doctl projects delete 89cbe40d-0208-476b-b763-92374c826d7b
```

### 19.8 New interview Q&A from this exercise

**Q: "Have you actually deployed this anywhere, or only designed for deployment?"**
A: Yes — it's running on a DigitalOcean droplet (`s-1vcpu-1gb`, Docker Compose, the same image built from this repo's `Dockerfile`), verified end-to-end over its public IP: health/ready checks, the full create -> redirect -> metadata lifecycle (with the cache proven via the access count), every error path (409/404/422/410), real link expiration with a real clock, and the actual concurrent-alias race — fired as two genuinely simultaneous HTTP requests over the public internet against a real Postgres instance, not a local test client.

**Q: "What's different between this deployment and what you'd do for real production traffic?"**
A: Three things, all purely infrastructural — no application code changes needed, which is the payoff of the layered design (Part 8): (1) TLS via a domain + reverse proxy or load balancer instead of raw HTTP on an IP; (2) a managed Postgres instance (e.g., DigitalOcean Managed Databases) instead of a `db` container sharing the same droplet as the app, so the database survives independently and gets automated backups; (3) multiple API instances behind a load balancer instead of one droplet running everything — safe by construction because correctness comes from the database (Part 6), not from anything one app instance remembers.

---
