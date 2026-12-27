# Inkwell — Scalable Multi-User Editorial Blog Platform

[![CI](https://github.com/saanvi221/inkwell/actions/workflows/ci.yml/badge.svg)](https://github.com/saanvi221/inkwell/actions/workflows/ci.yml)

**Live Demo:** _Add Render URL after deployment_

Inkwell is a production-hardened, multi-user publishing platform built with **Flask**, **PostgreSQL 16**, **Redis 7**, **SQLAlchemy 2.x**, and an editorial Light/Dark UI. Every performance figure below is measured directly by `scripts/benchmark.py` against a seeded **5,000-post** PostgreSQL database and live Redis cache—zero fabricated numbers.

## Screenshots

| Editorial Feed & Search | Author Studio (Split-Pane) | Measured Benchmarks |
| --- | --- | --- |
| `docs/screenshots/feed.png` | `docs/screenshots/studio.png` | `docs/screenshots/benchmarks.png` |

## Architecture

```mermaid
flowchart LR
    Browser["Editorial UI (Jinja2 + ES6 + CSP)"] --> Flask["Flask App Factory / Gunicorn"]
    Flask -->|"1. lookup (post:{slug}, feed:v{ver})"| Redis["Redis 7 (Upstash TLS)"]
    Flask -->|"2. on miss / write"| PG["PostgreSQL 16 (Neon)"]
    Flask -->|"auth & rate limits"| Limiter["Flask-Limiter (5/min auth)"]
    PG -->|"GIN FTS + Keyset B-Tree"| Flask
```

## Security & Engineering Highlights

| Area | Implementation |
| --- | --- |
| **Authentication** | Session-based auth with Werkzeug `scrypt` hashing, `HttpOnly`, `SameSite=Lax`, configurable `SESSION_COOKIE_SECURE` |
| **Authorization (RBAC)** | 3-tier roles (`reader`, `author`, `admin`) + strict ownership checks (`post.author_id == current_user.id or role == 'admin'`) preventing IDOR; admin self-demotion guard |
| **XSS & CSRF Protection** | Global `Flask-WTF` CSRF (`X-CSRFToken` header on `fetch`), `nh3` HTML sanitization with strict tag/attribute allowlist and `url_schemes={"http", "https"}` |
| **Security Headers** | Nonce-based `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin` |
| **Pagination & Search** | Base64 keyset cursor pagination (`(published_at, id) < (cursor_ts, cursor_id)` — zero `OFFSET`) + PostgreSQL GIN full-text search (`websearch_to_tsquery` + safe `<mark>` `ts_headline`) |
| **Caching & Abuse Guard** | Versioned Redis keys (`feed:v{ver}:...`) for O(1) write invalidation without `KEYS`/`SCAN`, plus `Flask-Limiter` (`5/min` on auth) with clean in-memory fallback |
| **Observability** | Live response headers (`X-Cache`, `X-Response-Time-Ms`, `X-Query-Mode`), collapsible bottom-right Telemetry Pill, `/health`, and `/benchmarks` |

## Real Measured Benchmarks (`5,000` Published Posts)

Copied directly from [`docs/benchmarks/REPORT.md`](docs/benchmarks/REPORT.md) (measured at `2026-12-25T10:01:30.412671+00:00` on `postgresql` + `redis`, Python `3.14.2`):

| Benchmark | Baseline | Optimized | Speedup |
| --- | ---: | ---: | ---: |
| Common (`postgresql`, 1000 matching docs) | ILIKE: `0.554 ms` | GIN FTS: `11.59 ms` | `0.05x` |
| Selective (`accep`, 1 matching docs) | ILIKE: `1.432 ms` | GIN FTS: `0.302 ms` | `4.74x` |
| Deep Pagination (depth `4000`, `server_execution_time`) | OFFSET: `4.573 ms` | Keyset: `0.069 ms` | `66.28x` |
| Post Read (end-to-end, includes Redis RTT; `redis`) | Cold DB: `820.04 ms` | Warm Cache: `205.526 ms` | `3.99x` |

> Note: Search and pagination timings are PostgreSQL server-side `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` execution times (excluding client/network RTT). For common terms, `ILIKE` with `LIMIT 20` can terminate early on a sequential scan; selective terms hit `ix_posts_fts_gin` directly. Redis timings are end-to-end and include network RTT.

## Automated Tests

- **PyTest Integration Suite:** **`19 passed`** (`pytest -v --tb=short`)
  - `tests/test_auth_rbac.py` — registration role lock, login/logout, RBAC `403`, author upgrade audit log, IDOR block, admin moderation & self-demotion guard
  - `tests/test_posts_cache.py` — CRUD, slug dedup, reading time, `MISS -> HIT` cache sequence, immediate invalidation on edit & delete
  - `tests/test_search_pagination.py` — disjoint keyset cursor pages, `400` on invalid cursor, tag filtering, safe `<mark>` snippets
  - `tests/test_security.py` — `nh3` XSS stripping, cover URL scheme validation, CSRF enforcement, `Flask-Limiter` `429`, `/health` & `/benchmarks` `200`

## REST API Surface

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/posts?limit&cursor&tag&q&sort` | Public | Keyset-paginated feed & GIN FTS search (`{items, next_cursor, has_more, query_mode, elapsed_ms}`) |
| `POST` | `/api/preview` | `author`/`admin` | Live Markdown → `nh3`-sanitized HTML preview |
| `POST` | `/api/posts` | `author`/`admin` | Create draft or published essay (sanitized + cache invalidated) |
| `PUT` | `/api/posts/<id>` | Owner/`admin` | Update essay & immediately invalidate cache |
| `DELETE` | `/api/posts/<id>` | Owner/`admin` | Delete essay & immediately invalidate cache |
| `GET` | `/health` | Public | DB (`SELECT 1`) and cache backend readiness probe |
| `GET` | `/benchmarks` | Public | Live dashboard reading `docs/benchmarks/latest.json` |

## Local Setup

```bash
python -m venv venv
venv\Scripts\activate          # Windows (or: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env         # Populate SECRET_KEY (DATABASE_URL/REDIS_URL optional locally)
flask --app run db upgrade
python scripts/seed_posts.py --posts 5000 --authors 20
python scripts/benchmark.py
python run.py
```

Run tests locally (isolated SQLite `:memory:` + `SimpleCache`, safe alongside `.env`):

```bash
pytest -v --tb=short
```

## Docker Compose (`web` + `postgres:16` + `redis:7`)

```bash
docker compose up --build
```

The app runs migrations automatically and starts Gunicorn at `http://127.0.0.1:5000`.

## Render Deployment Settings (Neon + Upstash)

- **Build Command:** `pip install -r requirements.txt`
- **Pre-Deploy / Start Command:** `flask --app run db upgrade && gunicorn "run:app" --bind 0.0.0.0:$PORT --workers 2 --threads 2 --timeout 60`
- **Health Check Path:** `/health`
- **Environment Variables (keys only):** `SECRET_KEY`, `FLASK_ENV` (`production`), `SESSION_COOKIE_SECURE` (`true`), `DATABASE_URL` (Neon PostgreSQL), `REDIS_URL` (Upstash `rediss://`)
