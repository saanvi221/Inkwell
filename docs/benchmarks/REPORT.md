# Inkwell Benchmark Report

Measured automatically by `scripts/benchmark.py` at `2026-12-25T10:01:30.412671+00:00`.

## Environment

- **Database Dialect:** `postgresql`
- **Cache Backend:** `redis`
- **Published Posts:** `5000` (Total rows: `5000`)
- **Python Version:** `3.14.2`

## Measured Results

| Benchmark | Baseline | Optimized | Speedup |
| --- | ---: | ---: | ---: |
| Common (`postgresql`, 1000 matching docs) | ILIKE: `0.554 ms` | GIN FTS: `11.59 ms` | `0.05x` |
| Selective (`accep`, 1 matching docs) | ILIKE: `1.432 ms` | GIN FTS: `0.302 ms` | `4.74x` |
| Deep Pagination (depth `4000`, server_execution_time) | OFFSET: `4.573 ms` | Keyset: `0.069 ms` | `66.28x` |
| Post Read (end-to-end, includes Redis RTT; `redis`) | Cold DB: `820.04 ms` | Warm Cache: `205.526 ms` | `3.99x` |

## Query Plan Notes

- Search timing scope: `server_execution_time`.
- Pagination timing scope: `server_execution_time`; `EXPLAIN ANALYZE` excludes client/network RTT.
- Redis timing is end-to-end and includes network RTT; it is not PostgreSQL server execution time.
- **Common ILIKE plan:** `Limit → Seq Scan; no index`; **GIN FTS plan:** `Limit → Seq Scan; no index`.
- **Selective ILIKE plan:** `Limit → Seq Scan; no index`; **GIN FTS plan:** `Limit → Bitmap Heap Scan → Bitmap Index Scan; ix_posts_fts_gin`.
- **Pagination OFFSET plan:** `Limit → Sort → Seq Scan; no index`.
- **Pagination keyset plan:** `Limit → Index Scan; ix_posts_feed_cursor`.
- ILIKE can win for common terms because `LIMIT 20` may stop an early sequential scan; selective terms can favor the GIN index.
