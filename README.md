# Inkwell — Scalable Multi-User Editorial Blog Platform

[![CI](https://github.com/saanvi221/inkwell/actions/workflows/ci.yml/badge.svg)](https://github.com/saanvi221/inkwell/actions/workflows/ci.yml)

**Live Demo:** [https://inkwell-9n1b.onrender.com](https://inkwell-9n1b.onrender.com)

Inkwell is a production-hardened, multi-user publishing platform built with **Flask**, **PostgreSQL 16**, **Redis 7**, **SQLAlchemy 2.x**, and a warm literary editorial UI (**Warm Archival Paper** / **Midnight Desk** / **Sepia Reading Room**). Every member can publish essays immediately, upload real photos (EXIF-stripped via Pillow), attach up to 6 external live reference URLs, bookmark a personal Reading List, and sign in with Email + Password or Email OTP.

## Architecture

```mermaid
flowchart LR
    Browser["Editorial UI (Jinja2 + ES6 + CSP Nonce)"] --> Flask["Flask App Factory / Gunicorn + Compress"]
    Flask -->|"1. lookup (post:{slug}, feed:v{ver}, OTP hashes)"| Redis["Redis 7 (Upstash TLS)"]
    Flask -->|"2. on miss / write"| PG["PostgreSQL 16 (Neon)"]
    Flask -->|"JPEG/PNG/WEBP (EXIF stripped)"| Media["Media Storage (Local / Cloudinary)"]
    Flask -->|"Email OTP adapter"| OTP["Gmail SMTP / Resend"]
```

## Key Features & Security Highlights

| Area | Implementation |
| --- | --- |
| **Simplified 2-Tier RBAC** | `user` (default for every signup/OTP login — can publish, upload photos, attach live links, bookmark, and edit/delete **only own posts**; cross-user attempts return `403` + `AuditLog`) and `admin` (full moderation, user roles, media gallery, audit log, self-demotion guard) |
| **Auth & OTP Login** | 2-tab `/login` (**Password** \| **Email OTP**); Email-only OTP registration (`pending_registrations` → active `users`); Gmail canonicalization (`ALLOW_ONLY_GMAIL` flag); HMAC-SHA256 hashed 6-digit OTPs (5m TTL, 60s cooldown, 5-attempt lockout, single-use, anti-enumeration); Werkzeug `scrypt` hashing + 10-char password min + brute-force lockout |
| **Safe Photo Uploads** | `POST /api/media/upload` (max 5 MB, JPEG/PNG/WEBP verified via magic bytes; rejects SVG/HTML/executables), re-encoded with Pillow (`exif_transpose`, EXIF/GPS stripped, max width `1600px`), UUID filenames, local `instance/uploads/` or optional Cloudinary HTTPS adapter, served with `X-Content-Type-Options: nosniff` + immutable cache |
| **Live URL Attachments** | Up to 6 external `http://`/`https://` reference cards per post (no server-side fetching / SSRF protection), rendered with `target="_blank" rel="noopener noreferrer nofollow ugc"` |
| **XSS, CSRF & Headers** | Global `Flask-WTF` CSRF (`X-CSRFToken`), `nh3` HTML sanitization, nonce-based `Content-Security-Policy`, `X-Frame-Options: DENY`, `Permissions-Policy`, conditional `HSTS`, `ProxyFix`, `Flask-Compress` |
| **Editorial Reading Room** | Warm Archival Paper (`#FAF7F2`) / Midnight Desk (`#11100E`) / Sepia mode, `Newsreader` + `Plus Jakarta Sans` + `JetBrains Mono`, Focus Mode, `A-`/`A+`, Serif/Sans toggle, auto TOC scroll-spy, Copy Code buttons, image lightbox, Command Palette (`/` / `Ctrl+K`) |
| **Minimal Public Surface** | Public `GET /health` returns only `{"status": "ok"}`; internal telemetry headers & pill are emitted **only** in `DEBUG=True` or for `admin` users; `/benchmarks` route removed (benchmark scripts and measured reports remain in `docs/benchmarks/`) |

## Measured Benchmarks (`5,000` Published Posts)

Historical benchmark measurements from [`docs/benchmarks/REPORT.md`](docs/benchmarks/REPORT.md) (`postgresql` + `redis`, Python `3.14.2`, `2026-12-25T10:01:30.412671+00:00`):

| Benchmark | Baseline | Optimized | Speedup |
| --- | ---: | ---: | ---: |
| Common (`postgresql`, 1000 matching docs) | ILIKE: `0.554 ms` | GIN FTS: `11.59 ms` | `0.05x` |
| Selective (`accep`, 1 matching docs) | ILIKE: `1.432 ms` | GIN FTS: `0.302 ms` | `4.74x` |
| Deep Pagination (depth `4000`, `server_execution_time`) | OFFSET: `4.573 ms` | Keyset: `0.069 ms` | `66.28x` |
| Post Read (end-to-end, includes Redis RTT; `redis`) | Cold DB: `820.04 ms` | Warm Cache: `205.526 ms` | `3.99x` |

## Automated Tests

- **PyTest Suite:** **`40 passed`** (`sqlite:///:memory:` + `SimpleCache` + `tmp_path` uploads, zero impact on remote Neon DB)
  - `tests/test_auth_rbac.py` (5 tests) — forced `user` role, 10-char password, immediate Studio access, cross-user `403` + `AuditLog` IDOR logging, admin moderation & self-demotion guard
  - `tests/test_dual_otp_registration.py` (6 tests) — mocked Gmail SMTP HTML email, pending registration activation, unverified login block, incorrect/expired/reused OTP, cooldown/5-attempt lockout, duplicate email generic error, provider failure preservation
  - `tests/test_media_links.py` (5 tests) — auth guard, JPEG EXIF stripping + `nosniff`, SVG/fake PNG/oversize blocking, media ownership `403`, live URL validation & `nofollow ugc`
  - `tests/test_otp_security.py` (8 tests) — Gmail canonicalization, `ALLOW_ONLY_GMAIL` toggle, email OTP login cooldown/single-use/lockout, `EMAIL_PROVIDER=smtp` override, App Password space stripping, port `465`/`587` SSL/STARTTLS, `MAIL_FROM` fallback, dotted Gmail end-to-end, premature `Verified` badge guard & cooldown reset on send failure
  - `tests/test_pool_and_latency.py` (3 tests) — Neon PostgreSQL `SQLALCHEMY_ENGINE_OPTIONS` hardening vs SQLite `{}`, DNS MX lookup disabled by default, single-`SELECT` duplicate email check
  - `tests/test_posts_cache.py` (4 tests) — CRUD/slug dedup/read time, admin `MISS -> HIT` sequence, write/delete invalidation, bookmark Reading List flow
  - `tests/test_search_pagination.py` (4 tests) — disjoint keyset cursor pages, `400` invalid cursor, tag filtering, safe `<mark>` snippets
  - `tests/test_security.py` (5 tests) — `nh3` XSS guard, cover URL scheme guard, CSRF enforcement, `429` rate limiting, minimal `/health`, `/benchmarks` `404`, non-admin telemetry hiding

## REST API Surface

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/posts?limit&cursor&tag&q&sort` | Public | Keyset-paginated feed & GIN FTS search |
| `POST` | `/api/preview` | Logged in | Live Markdown → `nh3`-sanitized HTML preview |
| `POST` | `/api/posts` | Logged in | Create draft/published essay with photos & up to 6 live links |
| `PUT` | `/api/posts/<id>` | Owner/`admin` | Update essay & immediately invalidate cache |
| `DELETE` | `/api/posts/<id>` | Owner/`admin` | Delete essay & immediately invalidate cache |
| `POST` | `/api/media/upload` | Logged in | Safe JPEG/PNG/WEBP upload (`15/hr`, EXIF stripped, max 5 MB) |
| `GET` | `/media/<filename>` | Public | Serve local uploaded media (`nosniff`, immutable cache) |
| `DELETE` | `/api/media/<id>` | Owner/`admin` | Delete uploaded image |
| `POST` | `/api/bookmarks/<id>` | Logged in | Toggle essay in Reading List |
| `POST` | `/auth/otp/request` | Public (`3/min`) | Request 6-digit Email OTP (anti-enumeration) |
| `POST` | `/auth/otp/verify` | Public (`10/min`) | Verify OTP, rotate session, sign in / create `user` |
| `GET` | `/health` | Public | Minimal readiness probe (`{"status": "ok"}`) |

## Local Setup

```bash
python -m venv venv
venv\Scripts\activate          # Windows (or: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env         # Optional external keys for Cloudinary / Resend / Gmail SMTP
flask --app run db upgrade
python scripts/seed_posts.py --posts 5000 --authors 20
python run.py
```

Run isolated tests locally:

```bash
set DATABASE_URL=sqlite:///:memory:
set REDIS_URL=
set FLASK_ENV=testing
pytest -v --tb=short
```

## Render Deployment

1. **Create Web Service** from this repository (Docker runtime using `Dockerfile`, or Python `3.12` native runtime).
2. **Pre-Deploy / Release Command:** `flask --app run db upgrade`
3. **Start Command (Docker default):** `gunicorn 'run:app' --bind 0.0.0.0:${PORT:-5000} --workers 2 --threads 4 --timeout 60 --access-logfile -`
4. **Health Check Path:** `/health` (database readiness); **Keep-Alive Ping:** `/ping` (database-free, Redis-free, rate-limit-exempt `"ok"` for `cron-job.org`)
5. **Notes:**
   - Configure **Cloudinary** in production so uploaded photos persist across container restarts.
   - Render Free blocks outbound SMTP (`25`/`465`/`587`). Set `EMAIL_PROVIDER=brevo` with `BREVO_API_KEY` and `BREVO_SENDER_EMAIL` (HTTPS port `443`) — or `EMAIL_PROVIDER=resend` with a verified domain and `RESEND_API_KEY`.

## Environment Variable Keys

- **Required in Production:** `SECRET_KEY` (32+ chars), `FLASK_ENV=production`, `DATABASE_URL` (PostgreSQL), `SESSION_COOKIE_SECURE=true`, `TRUST_PROXY=true`
- **Recommended in Production:** `REDIS_URL` (Upstash `rediss://` for shared cache, rate limiting, and OTP storage), `CLOUDINARY_URL` (or `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`)
- **Email OTP:** `EMAIL_PROVIDER` (`auto` \| `brevo` \| `smtp` \| `resend`), `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME`, `MAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`, `RESEND_API_KEY`, `ALLOW_ONLY_GMAIL`, `CHECK_EMAIL_DELIVERABILITY`, `OTP_EXPIRY_SECONDS`, `OTP_RESEND_COOLDOWN`, `OTP_MAX_ATTEMPTS`
