# Deployment & Developer Guide

A practical, step-by-step runbook for building, running, and deploying this
service — as opposed to `INTERVIEW_GUIDE.md`, which explains *why* the
codebase is built the way it is. Use this document when you actually need to
get the service running somewhere (your laptop, CI, or a cloud VM).

---

## 1. Overview

| | |
|---|---|
| **Language / framework** | Python 3.12, FastAPI |
| **Database** | PostgreSQL 16 (SQLite in-memory for tests only) |
| **Migrations** | Alembic |
| **Containerization** | One Docker image, two roles (`api` / `migrate`) via command override |
| **Local orchestration** | Docker Compose (`db` + `migrate` + `api`) |
| **CI** | GitHub Actions — lint, test, Docker build on every push/PR |

---

## 2. Prerequisites

| Tool | Needed for |
|---|---|
| Python 3.11+ | Running the app or tests without Docker |
| Docker + Docker Compose plugin | Local full-stack runs, building the image, cloud deployment |
| `make` | Convenience commands (optional — every target is a one-line command you can run directly) |
| `psql` or any Postgres client (optional) | Inspecting the database directly |
| `doctl` (optional) | Only needed if deploying to DigitalOcean via CLI, as in Part 8 below |

---

## 3. Local Development (no Docker required)

### 3.1 Clone and install

```bash
git clone https://github.com/mishraishika24-pixel/url-shortener.git
cd url-shortener
make install        # creates .venv, installs the package + dev dependencies
```

`make install` is equivalent to:
```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ".[dev]"
```

### 3.2 Configure environment variables

```bash
cp .env.example .env
```

The defaults in `.env.example` point at a Postgres instance on `localhost:5432`
with credentials `postgres`/`postgres` — matching what `docker compose up db`
provides. Adjust `DATABASE_URL` if you're running your own Postgres instance.
Full variable reference is in Part 6.

### 3.3 Get a database

Either run just the `db` service from Compose:
```bash
docker compose up -d db
```
or point `DATABASE_URL` at any Postgres instance you already have running.

### 3.4 Apply migrations

```bash
make migrate         # equivalent to: python -m alembic upgrade head
```

### 3.5 Run the API

```bash
make run              # uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Visit `http://localhost:8000/docs` for interactive OpenAPI docs, or
`http://localhost:8000/health` to confirm it's up.

### 3.6 Run tests and lint

```bash
make test             # pytest, in-memory SQLite, no Docker/Postgres needed
make test-cov          # same, with a coverage report
make lint              # ruff check .
```

Tests never touch the `DATABASE_URL` you configured above — they always use
an isolated in-memory (or, for the one concurrency test, temp-file) SQLite
database, so you can run `make test` at any time without a running Postgres.

### 3.7 Creating a new migration

After changing a model in `app/models/`:
```bash
make migration m="add some_column to short_urls"
```
This runs `alembic revision --autogenerate -m "..."`. **Always review the
generated migration file** in `alembic/versions/` before applying it —
autogenerate is a helpful starting point, not a guarantee of correctness.

---

## 4. Building the Docker Image

```bash
docker build -t urlshortener-service:local .
```

One image serves two roles depending on the command it's launched with:
- `uvicorn app.main:app --host 0.0.0.0 --port 8000` → the API
- `alembic upgrade head` → the one-shot migration job

You don't need to build two separate images — `docker-compose.yml` overrides
the command per-service (see next section).

---

## 5. Running the Full Stack Locally with Docker Compose

```bash
make up          # docker compose up --build -d
make logs        # docker compose logs -f
make down        # docker compose down -v (also drops the Postgres volume)
```

Startup order is enforced by health checks and completion conditions, not
just container start order:

```mermaid
flowchart LR
    DB["db (postgres:16-alpine)"] -->|"healthy (pg_isready)"| M["migrate (alembic upgrade head)"]
    M -->|"exited 0"| API["api (uvicorn)"]
```

Once up, the API is at `http://localhost:8000` and Postgres is exposed on
`localhost:5432` (for local inspection only — see Part 8 for why this port
is *not* opened on a cloud deployment).

**If port 5432 or 8000 is already taken** by another project's containers,
either stop that project's stack or run this one with remapped ports via a
`docker-compose.override.yml`:
```yaml
services:
  db:
    ports: ["5433:5432"]
  api:
    ports: ["8001:8000"]
```

---

## 6. Environment Variables Reference

| Variable | Default | Purpose |
|---|---|---|
| `APP_NAME` | `url-shortener` | Shown in the OpenAPI title. |
| `ENVIRONMENT` | `development` | Free-form label, included in the startup log line — useful for filtering logs by environment. |
| `LOG_LEVEL` | `INFO` | Passed straight to Python's `logging`. |
| `DATABASE_URL` | `postgresql+psycopg2://postgres:postgres@localhost:5432/urlshortener` | SQLAlchemy connection string. |
| `SHORT_CODE_LENGTH` | `7` | Length of randomly generated codes (base62). |
| `MAX_GENERATION_ATTEMPTS` | `5` | How many times to retry on a random-code collision before giving up (`503`). |
| `MAX_URL_LENGTH` | `2048` | Max accepted length for the submitted long URL. |
| `CACHE_MAX_SIZE` | `10000` | Max number of entries in the in-process TTL cache. |
| `CACHE_TTL_SECONDS` | `300` | How long a cache entry lives before eviction (independent of a link's own `expires_at`). |
| `BASE_URL` | `http://localhost:8000` | Used to build the full `short_url` returned to clients — **must be set to the real public URL in any non-local deployment** (see Part 8.5). |

All of these are read by `app/core/config.py::Settings` (env vars first, then
`.env`, then the defaults above) and are validated at startup — a malformed
value fails fast instead of surfacing as a confusing runtime error.

---

## 7. CI/CD Pipeline

`.github/workflows/ci.yml` runs on every push to `main` and every pull
request:

```mermaid
flowchart LR
    A[checkout] --> B["setup Python 3.12"]
    B --> C["pip install -e '.[dev]'"]
    C --> D["ruff check ."]
    D --> E["pytest --cov=app"]
    E --> F["docker build"]
```

Any step failing (a lint violation, a failing test, a broken Dockerfile)
fails the whole pipeline. There's no separate deploy step in CI — deployment
is a manual runbook (Part 8), which is an intentional scope decision for a
project this size (see `INTERVIEW_GUIDE.md` Part 8 for the trade-off).

---

## 8. Deploying to a Cloud VM (runbook)

This is the exact, repeatable process used for the real deployment
documented in `INTERVIEW_GUIDE.md` Part 19, generalized so it can be re-run
against a fresh VM (DigitalOcean or otherwise). It assumes a VM with Docker
and the Docker Compose plugin already installed (DigitalOcean's
`docker-20-04` marketplace image provides this out of the box).

### 8.1 Provision the VM

Using DigitalOcean as the reference provider:

```bash
# Smallest droplet size that satisfies both the app's needs and the
# docker-20-04 marketplace image's 25GB disk minimum.
doctl compute droplet create <name> \
  --region <region> \
  --size s-1vcpu-1gb \
  --image docker-20-04 \
  --ssh-keys <your-ssh-key-id> \
  --tag-names <tag> \
  --wait
```

Any VM with Docker + Compose works the same way — DigitalOcean is not a hard
requirement of the application itself.

### 8.2 Lock down the firewall

Only open what's actually needed from the public internet: SSH and the
API port. **Do not expose Postgres's 5432 publicly** — `docker-compose.yml`
maps it to the host for local-dev convenience, but a firewall (or cloud
security group) is what actually keeps it private on a public VM.

```bash
doctl compute firewall create \
  --name <name> \
  --inbound-rules "protocol:tcp,ports:22,address:0.0.0.0/0,address:::/0 protocol:tcp,ports:8000,address:0.0.0.0/0,address:::/0" \
  --outbound-rules "protocol:tcp,ports:1-65535,address:0.0.0.0/0,address:::/0 protocol:udp,ports:1-65535,address:0.0.0.0/0,address:::/0 protocol:icmp,ports:0,address:0.0.0.0/0,address:::/0" \
  --droplet-ids <droplet-id>
```

### 8.3 Ship the code

Either `git clone` the repo directly on the VM (simplest if the VM has
access to the git remote), or `rsync` from your machine:

```bash
rsync -avz --delete \
  --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' \
  --exclude '.ruff_cache' --exclude '.git' --exclude '*.egg-info' \
  --exclude '.coverage' --exclude 'htmlcov' \
  -e "ssh -i <path-to-key>" \
  ./ root@<vm-ip>:/root/urlshortener-service/
```

### 8.4 Set production environment overrides

`docker-compose.yml` is meant to work unmodified for local dev. For a real
deployment, add a `docker-compose.override.yml` **on the VM only** (don't
commit VM-specific values) to override anything environment-specific —
most importantly `BASE_URL`, since it's baked into every `short_url`
returned by the create endpoint:

```yaml
services:
  api:
    environment:
      BASE_URL: http://<vm-public-ip>:8000     # or https://yourdomain.com once TLS is set up
      ENVIRONMENT: production
```

### 8.5 Build and start

```bash
ssh root@<vm-ip>
cd /root/urlshortener-service
docker compose up --build -d
docker compose ps                 # confirm db + api are both healthy
docker compose logs migrate       # confirm the migration ran and exited 0
```

### 8.6 Verify end-to-end

From a *different* machine (not the VM itself), over the public internet:

```bash
curl -s http://<vm-ip>:8000/health
curl -s http://<vm-ip>:8000/ready

curl -s -X POST http://<vm-ip>:8000/api/v1/urls \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://example.com/smoke-test"}'
# -> {"code": "...", "short_url": "http://<vm-ip>:8000/...", ...}

curl -sD - -o /dev/null http://<vm-ip>:8000/<code-from-above>   # expect 302
```

If `/health` and `/ready` both return `200` and the redirect returns `302`
with the right `Location` header, the deployment is good.

### 8.7 Redeploying an update

```bash
rsync ... (same command as 8.3, run again)
ssh root@<vm-ip> "cd /root/urlshortener-service && docker compose up --build -d"
```
`migrate` re-runs `alembic upgrade head` on every deploy — this is a no-op
if there's nothing new to migrate, and applies new migrations automatically
if there are. `api` is only recreated if its image changed.

### 8.8 Rollback

Because everything is defined in the git repo (application code, schema
migrations, `docker-compose.yml`), rolling back is: check out the previous
commit/tag, `rsync` it to the VM, and `docker compose up --build -d` again.
There is deliberately no in-place "hot patch" workflow — always roll back to
a known-good, version-controlled state.

Note: **rolling back application code does not automatically reverse a
schema migration.** If the previous version's code is incompatible with a
migration that already ran, also run `alembic downgrade <revision>` before
switching the code back — check `alembic/versions/` for the down-revision
you need.

### 8.9 Teardown

```bash
doctl compute droplet delete <name> --force
doctl compute firewall delete <firewall-id> --force
doctl projects delete <project-id>     # if you created a dedicated project
```

---

## 9. Troubleshooting

Real issues hit while building and deploying this project, and their fixes:

| Symptom | Cause | Fix |
|---|---|---|
| `Bind for 0.0.0.0:5432 failed: port is already allocated` | Another project's Postgres container is already using that port locally | Stop the other stack, or remap ports via `docker-compose.override.yml` (Part 5) |
| `failed to xattr ...: permission denied` when building from a Compose file in `/tmp` (macOS) | Docker Desktop's file-sharing permissions don't cover `/tmp` cleanly | Keep compose files inside the project directory, not in `/tmp` |
| SSH connection refused right after creating a cloud VM | Instance is still booting; SSH daemon isn't up yet | Retry with a short backoff loop for 30–60 seconds after the VM reports "active" |
| `short_url` in API responses points at `localhost` even when deployed remotely | `BASE_URL` still has its local-dev default | Set `BASE_URL` via `docker-compose.override.yml` on the VM (Part 8.4) |
| `migrate` container exits non-zero | A bad migration, or `DATABASE_URL` pointing at the wrong host | `docker compose logs migrate` for the real Alembic error; confirm `db` is healthy first |
| `api` never becomes healthy | Usually means `migrate` didn't complete successfully, since `api` depends on `service_completed_successfully` | Check `migrate` logs before `api` logs |

---

## 10. Production Readiness Checklist

Before pointing real user traffic at a deployment like this, address the
gaps documented in `INTERVIEW_GUIDE.md` Part 12/17:

- [ ] TLS via a domain + reverse proxy (Caddy/nginx) or a managed load balancer — no deployment described here terminates TLS
- [ ] Rate limiting on `POST /api/v1/urls`
- [ ] Managed Postgres (automated backups, failover) instead of a `db` container on the same VM as the app
- [ ] Swap the in-process cache for Redis if running more than one API instance
- [ ] A real metrics endpoint (`/metrics`) if you need dashboards/alerting beyond structured logs
