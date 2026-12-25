# PLAN.md — Inkwell (Scalable Multi-User Blog Management Platform)

Single source of truth for building Inkwell (Version B upgrade of my Flask + SQLite WebRoj blog project) with PostgreSQL, Redis, keyset pagination, full-text search, security hardening, PyTest CI, and an editorial UI/UX.

## 1. Architectural Rules & Locked Stack

- **Backend:** Python 3.12+ (`python:3.12-slim` in Docker/CI; compatible package specs for Python 3.12–3.14), Flask (Application Factory `create_app()` + Blueprints), SQLAlchemy 2.x, Flask-Migrate (Alembic), Gunicorn.
- **Database:** PostgreSQL (Neon free tier in production; `psycopg[binary]`, normalizing `postgres://` and `postgresql://` URLs to `postgresql+psycopg://`, with `SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}`). Fall back cleanly to SQLite only when `DATABASE_URL` is unset in local unit/test mode.
- **Caching & Abuse Protection:** Redis (Upstash `rediss://` TLS URL in production) via a `CacheService` wrapper using versioned feed keys (`feed:v{ver}:...`) instead of slow `KEYS`/`SCAN`, plus Flask-Limiter (falling back cleanly to in-memory `SimpleCache` / `memory://` when `REDIS_URL` is unset).
- **Security & Auth:**
  - Session-based authentication using Werkzeug `scrypt` password hashing, `HttpOnly`, `SameSite=Lax`, and configurable `SESSION_COOKIE_SECURE` (reading `SESSION_COOKIE_SECURE` with fallback to `COOKIE_SECURE`; `.env.example` standardized on `SESSION_COOKIE_SECURE`).
  - 3-tier RBAC (`reader`, `author`, `admin`) + strict ownership checks (`post.author_id == current_user.id or current_user.role == 'admin'`) to prevent IDOR.
  - Flask-WTF CSRF protection globally (JSON `fetch` calls send `X-CSRFToken` from `<meta name="csrf-token">`).
  - `nh3` HTML/XSS sanitization with an explicit tag/attribute allowlist and `url_schemes={"http", "https"}`.
  - Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, sensible CSP).
- **Frontend & UI/UX:**
  - Server-rendered Jinja2 templates + clean CSS design tokens + modular Vanilla ES6+ JS (zero heavy SPA build step).
  - Editorial aesthetic (Substack × Linear): Newsreader (serif headlines & reading body), Inter (UI chrome), JetBrains Mono (code, SQL plans, telemetry).
  - Zero-flash Light/Dark mode (`#FAFAF9` / `#0F1115`) persisted in `localStorage`.
  - `68ch` centered article prose width, reading progress bar, skeleton loaders, toast notifications, custom delete confirmation modals (no browser `alert()`/`confirm()`), and `/` / `⌘K` Command Palette search modal.
  - Subtle collapsible bottom-right Live Telemetry Pill reading real response headers (`X-Cache`, `X-Response-Time-Ms`, `X-Query-Mode`).
- **Testing & DevOps:** PyTest integration suite, GitHub Actions CI with real `postgres:16` and `redis:7` service containers, `Dockerfile`, `docker-compose.yml`, `/health` endpoint, Render deployment.
- **Honesty Rule:** Never invent or hardcode fake benchmark metrics, latency drops, or test counts anywhere in the UI, seed files, or `README.md`. Always display real measured data from actual scripts or live response headers.

## 2. Folder Structure

```text
inkwell/
├── .github/
│   └── workflows/
│       └── ci.yml                      # Runs PyTest against real postgres:16 & redis:7
├── app/
│   ├── __init__.py                     # create_app() factory, blueprints, headers, errors
│   ├── config.py                       # Base / Development / Testing / Production configs
│   ├── extensions.py                   # db, migrate, cache, limiter, csrf
│   ├── models.py                       # User, Tag, PostTag, Post, AuditLog + indexes
│   ├── services/
│   │   ├── cache.py                    # Redis CacheService + versioned feed invalidation
│   │   ├── sanitizer.py                # Markdown rendering + nh3 XSS allowlist
│   │   ├── search.py                   # PostgreSQL GIN FTS + keyset cursor pagination
│   │   └── telemetry.py                # X-Cache, X-Response-Time-Ms, X-Query-Mode
│   ├── routes/
│   │   ├── auth.py                     # /register, /login, /logout, /profile
│   │   ├── posts.py                    # /, /posts/<slug>, /studio
│   │   ├── api.py                      # /api/posts?q=... (feed + search), /api/preview
│   │   ├── admin.py                    # /admin (moderation, users, audit log)
│   │   ├── health.py                   # /health (DB + cache connectivity check)
│   │   └── benchmarks.py               # /benchmarks (reads docs/benchmarks/latest.json)
│   ├── templates/
│   │   ├── base.html
│   │   ├── index.html
│   │   ├── post_detail.html
│   │   ├── studio.html
│   │   ├── benchmarks.html
│   │   ├── auth/
│   │   ├── admin/
│   │   ├── components/
│   │   └── errors/
│   └── static/
│       ├── css/app.css
│       └── js/{app.js, studio.js, telemetry.js}
├── scripts/
│   ├── seed_posts.py                   # Faker CLI seeder (5,000+ posts, 20 authors)
│   └── benchmark.py                    # Real EXPLAIN ANALYZE + OFFSET vs Keyset + Redis
├── docs/
│   ├── benchmarks/                     # latest.json & REPORT.md generated by script
│   └── screenshots/                    # Screenshots for README.md
├── tests/
│   ├── conftest.py
│   ├── test_auth_rbac.py
│   ├── test_posts_cache.py
│   ├── test_search_pagination.py
│   └── test_security.py
├── migrations/                         # Managed by Flask-Migrate (Alembic)
├── .env.example
├── .gitignore
├── requirements.txt
├── run.py
├── Dockerfile
├── docker-compose.yml
├── PLAN.md
└── README.md
```

## 3. Build Phases & Verification Checklist

### Phase 1: Core Backend Foundation, PostgreSQL Schema & Editorial Home Feed

- [x] `requirements.txt`, `.env.example`, `app/config.py`, `app/extensions.py`, `app/__init__.py`, `run.py`, `app/routes/health.py`
- [x] Models: `User`, `Tag`, `PostTag`, `Post` (composite index `ix_posts_feed_cursor` on `(status, published_at DESC, id DESC)`), `AuditLog`
- [x] Custom styled error pages (`403`, `404`, `429`, `500`)
- [x] Editorial CSS design system (`Newsreader`/`Inter`/`JetBrains Mono`), zero-flash Light/Dark mode, sticky top bar, `index.html` grid, `post_detail.html` with `68ch` measure and reading progress bar
- [x] Verify: `GET /health` returns `200` (`"db": "up"`) and `/` renders cleanly.

### Phase 2: Auth, 3-Tier RBAC, Keyset Pagination & GIN Full-Text Search

- [ ] `/register`, `/login`, `/logout`, `/profile` with `scrypt` hashing, CSRF meta + `apiFetch()`, Flask-Limiter (`5/min` on auth)
- [ ] `@login_required`, `@roles_required(*roles)`, ownership check helper (no IDOR)
- [ ] `GET /api/posts?q=...` as the single endpoint for both base64 keyset cursor pagination (`(published_at, id) < (cursor_ts, cursor_id)` — zero `OFFSET`) and Command Palette search
- [ ] Alembic migration adding PostgreSQL GIN index on `to_tsvector('english', ...)` (dialect-guarded)
- [ ] Command Palette Search Modal (`/`, `⌘K`) with debounced fetch, keyboard navigation, and `<mark>` snippets
- [ ] Verify: Cursor returns non-overlapping pages, non-admin gets `403`, rate limit triggers `429`.

### Phase 3: Author Studio, nh3 XSS Guard, Admin Console & Redis Telemetry

- [ ] `app/services/sanitizer.py`: Markdown → `nh3.clean()` allowlist, reading-time calculation, unique slugs
- [ ] Split-pane Markdown editor (`/studio/new`, `/studio/<id>/edit`) with live `POST /api/preview`, tag pills, custom delete confirm modal, toast notifications
- [ ] Admin Console (`/admin`): Posts Moderation, Users & Roles (self-demotion guard), Audit Log
- [ ] `CacheService` (Upstash Redis `rediss://` + `SimpleCache` fallback) with versioned feed keys (`feed:v{ver}`) and immediate invalidation on write
- [ ] Middleware emitting `X-Response-Time-Ms`, `X-Cache`, `X-Query-Mode` + collapsible bottom-right Live Telemetry Pill
- [ ] Verify: `<script>`/`onerror=` stripped in preview and saved posts; `X-Cache` flips `MISS` → `HIT` and invalidates immediately on edit.

### Phase 4: 5,000+ Post Seeding, Honest Benchmarks & `/benchmarks` Page

- [ ] `scripts/seed_posts.py` supporting `--posts 5000 --authors 20 --reset` in batches of `500`
- [ ] `scripts/benchmark.py` measuring real `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` (`ILIKE` vs GIN), `OFFSET` vs Keyset cursor, and cold DB vs warm Redis hits
- [ ] Write raw outputs to `docs/benchmarks/latest.json` and `docs/benchmarks/REPORT.md`
- [ ] `/benchmarks` dashboard reading `latest.json` (plus inline SVG architecture diagram)
- [ ] Verify: Real measured numbers render cleanly on `/benchmarks` in Light and Dark modes.

### Phase 5: PyTest Suite, GitHub Actions CI, Docker, Render & README

- [ ] 18–22 PyTest integration tests across `test_auth_rbac.py`, `test_posts_cache.py`, `test_search_pagination.py`, `test_security.py`
- [ ] `.github/workflows/ci.yml` running `flask --app run db upgrade` and `pytest -v` against real `postgres:16` and `redis:7` containers
- [ ] `Dockerfile` (non-root user, Gunicorn) + `docker-compose.yml` (`web`, `postgres:16`, `redis:7`)
- [ ] Render deployment checklist + recruiter-grade `README.md` with CI badge, live link, screenshots, Mermaid diagram, API table, and real benchmarks
- [ ] Verify: `pytest -v` passes locally and GitHub Actions CI turns green on `main`.
