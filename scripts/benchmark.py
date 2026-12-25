
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import desc, func, select, text, tuple_

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Post  # noqa: E402
from app.services.cache import CacheService, cache_service  # noqa: E402
from app.services.search import serialize_post_detail  # noqa: E402


def _median_ms(samples: list[float]) -> float:
    return round(statistics.median(samples), 3) if samples else 0.0


def _run_pg_explain(sql_str: str, params: dict) -> dict:
    rows = db.session.execute(
        text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql_str}"),
        params,
    ).scalar_one()

    plan_doc = rows[0] if isinstance(rows, list) else rows
    plan = plan_doc.get("Plan", {})
    plan_nodes = []
    index_names = set()

    def collect_nodes(node: dict) -> None:
        node_type = node.get("Node Type", "Unknown")
        plan_nodes.append(node_type)

        if node.get("Index Name"):
            index_names.add(node["Index Name"])

        for child in node.get("Plans", []):
            collect_nodes(child)

    collect_nodes(plan)

    return {
        "execution_time_ms": round(
            float(plan_doc.get("Execution Time", 0.0)), 3
        ),
        "planning_time_ms": round(
            float(plan_doc.get("Planning Time", 0.0)), 3
        ),
        "node_type": plan.get("Node Type", "Unknown"),
        "plan_nodes": plan_nodes,
        "index_names": sorted(index_names),
        "actual_rows": plan.get("Actual Rows", 0),
        "raw": plan_doc,
    }


def _median_pg_explain(sql_str: str, params: dict) -> tuple[float, dict]:
    _run_pg_explain(sql_str, params)
    runs = [_run_pg_explain(sql_str, params) for _ in range(3)]

    return (
        _median_ms([run["execution_time_ms"] for run in runs]),
        runs[-1],
    )


def _benchmark_search(is_postgres: bool) -> dict:
    common_term = "postgresql"

    if is_postgres:
        vector_query = """
            SELECT to_tsvector(
                'english',
                coalesce(title, '') || ' ' ||
                coalesce(excerpt, '') || ' ' ||
                coalesce(body_html, '')
            )
            FROM posts
        """

        stats_sql = f"SELECT word, ndoc FROM ts_stat($${vector_query}$$)"

        # Get both the word and its document count.
        common_row = db.session.execute(
            text(f"{stats_sql} WHERE word = :term"),
            {"term": common_term},
        ).first()

        common_count = int(common_row[1]) if common_row else 0

        rare_row = db.session.execute(
            text(
                f"{stats_sql} WHERE ndoc BETWEEN 1 AND 25 "
                "AND word ~ '^[a-z]{4,}$' "
                "ORDER BY ndoc, word LIMIT 1"
            )
        ).first()

        rare_term, rare_count = (
            rare_row if rare_row else ("inkwellbenchmarknohit", 0)
        )

        ilike_sql = """
            SELECT id, title
            FROM posts
            WHERE status = 'published'
              AND (
                title ILIKE :pat
                OR excerpt ILIKE :pat
                OR body_html ILIKE :pat
              )
            LIMIT 20
        """

        gin_sql = """
            SELECT id, title
            FROM posts
            WHERE status = 'published'
              AND to_tsvector(
                    'english',
                    coalesce(title, '') || ' ' ||
                    coalesce(excerpt, '') || ' ' ||
                    coalesce(body_html, '')
                  ) @@ websearch_to_tsquery('english', :q)
            LIMIT 20
        """

        cases = {}

        for label, term, document_count in (
            ("common", common_term, int(common_count)),
            ("selective", rare_term, int(rare_count)),
        ):
            ilike_ms, ilike_plan = _median_pg_explain(
                ilike_sql,
                {"pat": f"%{term}%"},
            )

            gin_ms, gin_plan = _median_pg_explain(
                gin_sql,
                {"q": term},
            )

            cases[label] = {
                "query": term,
                "matching_documents": document_count,
                "ilike_ms": ilike_ms,
                "gin_ms": gin_ms,
                "speedup_x": (
                    round(ilike_ms / gin_ms, 2)
                    if gin_ms > 0
                    else None
                ),
                "ilike_plan": ilike_plan,
                "gin_plan": gin_plan,
            }

        return {
            "mode": "postgresql-explain-analyze",
            "timing_scope": "server_execution_time",
            "cases": cases,
        }

    # SQLite fallback
    ilike_times = []

    for _ in range(5):
        t0 = time.perf_counter()

        db.session.scalars(
            select(Post)
            .where(
                Post.status == "published",
                Post.title.ilike(f"%{common_term}%"),
            )
            .limit(20)
        ).all()

        ilike_times.append((time.perf_counter() - t0) * 1000)

    return {
        "mode": "sqlite-fallback",
        "timing_scope": "client_wall_time",
        "cases": {
            "common": {
                "query": common_term,
                "matching_documents": None,
                "ilike_ms": _median_ms(ilike_times),
                "gin_ms": None,
                "speedup_x": None,
                "ilike_plan": {
                    "note": "SQLite fallback; PostgreSQL EXPLAIN unavailable."
                },
                "gin_plan": {
                    "note": "SQLite fallback; PostgreSQL GIN FTS not active."
                },
            }
        },
    }


def _benchmark_pagination(
    published_count: int,
    is_postgres: bool,
) -> dict:
    deep_offset = min(4000, max(0, published_count - 20))

    anchor = db.session.execute(
        select(Post.published_at, Post.id)
        .where(
            Post.status == "published",
            Post.published_at.is_not(None),
        )
        .order_by(desc(Post.published_at), desc(Post.id))
        .offset(max(0, deep_offset - 1))
        .limit(1)
    ).first()

    if is_postgres:
        offset_sql = """
            SELECT id, title, slug
            FROM posts
            WHERE status = 'published'
              AND published_at IS NOT NULL
            ORDER BY published_at DESC, id DESC
            LIMIT 12 OFFSET :deep_offset
        """

        offset_ms, offset_plan = _median_pg_explain(
            offset_sql,
            {"deep_offset": deep_offset},
        )

        keyset_ms = offset_ms
        keyset_plan = {"note": "No keyset cursor is available."}

        if anchor is not None:
            anchor_ts, anchor_id = anchor

            keyset_sql = """
                SELECT id, title, slug
                FROM posts
                WHERE status = 'published'
                  AND published_at IS NOT NULL
                  AND (published_at, id) < (:anchor_ts, :anchor_id)
                ORDER BY published_at DESC, id DESC
                LIMIT 12
            """

            keyset_ms, keyset_plan = _median_pg_explain(
                keyset_sql,
                {
                    "anchor_ts": anchor_ts,
                    "anchor_id": anchor_id,
                },
            )

        timing_scope = "server_execution_time"

    else:
        offset_samples = []

        for _ in range(5):
            t0 = time.perf_counter()

            db.session.execute(
                select(Post.id, Post.title, Post.slug)
                .where(
                    Post.status == "published",
                    Post.published_at.is_not(None),
                )
                .order_by(
                    desc(Post.published_at),
                    desc(Post.id),
                )
                .offset(deep_offset)
                .limit(12)
            ).all()

            offset_samples.append((time.perf_counter() - t0) * 1000)

        keyset_samples = []

        if anchor is not None:
            anchor_ts, anchor_id = anchor

            for _ in range(5):
                t0 = time.perf_counter()

                db.session.execute(
                    select(Post.id, Post.title, Post.slug)
                    .where(
                        Post.status == "published",
                        Post.published_at.is_not(None),
                        tuple_(Post.published_at, Post.id)
                        < (anchor_ts, anchor_id),
                    )
                    .order_by(
                        desc(Post.published_at),
                        desc(Post.id),
                    )
                    .limit(12)
                ).all()

                keyset_samples.append(
                    (time.perf_counter() - t0) * 1000
                )

        offset_ms = _median_ms(offset_samples)
        keyset_ms = (
            _median_ms(keyset_samples)
            if keyset_samples
            else offset_ms
        )

        offset_plan = {
            "note": "SQLite fallback; client wall time, not EXPLAIN ANALYZE."
        }
        keyset_plan = {
            "note": "SQLite fallback; client wall time, not EXPLAIN ANALYZE."
        }

        timing_scope = "client_wall_time"

    speedup = (
        round(offset_ms / keyset_ms, 2)
        if keyset_ms > 0
        else None
    )

    return {
        "timing_scope": timing_scope,
        "offset_depth": deep_offset,
        "offset_ms": offset_ms,
        "keyset_ms": keyset_ms,
        "speedup_x": speedup,
        "offset_plan": offset_plan,
        "keyset_plan": keyset_plan,
    }


def _benchmark_cache() -> dict:
    sample_post = db.session.scalar(
        select(Post)
        .where(Post.status == "published")
        .order_by(desc(Post.published_at), desc(Post.id))
        .limit(1)
    )

    if sample_post is None:
        return {
            "backend": cache_service.active_backend(),
            "cold_db_ms": 0.0,
            "warm_cache_ms": 0.0,
            "speedup_x": None,
        }

    slug = sample_post.slug
    key = cache_service.post_key(slug)
    backend = cache_service.active_backend()

    cold_samples = []

    for _ in range(5):
        cache_service.delete(key)
        db.session.expire_all()

        t0 = time.perf_counter()

        post_obj = db.session.scalar(
            select(Post).where(
                Post.slug == slug,
                Post.status == "published",
            )
        )

        if post_obj is None:
            raise RuntimeError(
                f"Published sample post disappeared: {slug}"
            )

        payload = serialize_post_detail(post_obj)

        cache_service.set_json(
            key,
            payload,
            CacheService.POST_TTL,
        )

        cold_samples.append((time.perf_counter() - t0) * 1000)

    warm_samples = []

    for _ in range(20):
        t0 = time.perf_counter()
        hit = cache_service.get_json(key)

        # Keep this assertion: a missing cache value is a real benchmark failure.
        assert hit is not None, (
            f"Cache returned None for key {key!r}; "
            f"backend reported {cache_service.backend_label()!r}"
        )

        warm_samples.append((time.perf_counter() - t0) * 1000)

    cold_ms = _median_ms(cold_samples)
    warm_ms = _median_ms(warm_samples)

    speedup = (
        round(cold_ms / warm_ms, 2)
        if warm_ms > 0
        else None
    )

    return {
        "backend": backend,
        "sample_slug": slug,
        "cold_db_ms": cold_ms,
        "warm_cache_ms": warm_ms,
        "speedup_x": speedup,
    }


def _write_report(data: dict, report_path: Path) -> None:
    env = data["environment"]
    search = data["search"]
    pag = data["pagination"]
    cache = data["cache"]
    cases = search["cases"]

    pag_speedup = (
        f"{pag['speedup_x']}x"
        if pag.get("speedup_x")
        else "N/A"
    )

    cache_speedup = (
        f"{cache['speedup_x']}x"
        if cache.get("speedup_x")
        else "N/A"
    )

    def plan_description(plan: dict) -> str:
        if "plan_nodes" not in plan:
            return plan.get("note", "N/A")

        nodes = " → ".join(plan["plan_nodes"])
        indexes = ", ".join(plan["index_names"]) or "no index"

        return f"{nodes}; {indexes}"

    def search_rows() -> list[str]:
        rows = []

        for label, case in cases.items():
            document_count = (
                "N/A"
                if case["matching_documents"] is None
                else case["matching_documents"]
            )

            gin_value = (
                f"{case['gin_ms']} ms"
                if case["gin_ms"] is not None
                else "N/A (SQLite)"
            )

            speedup = (
                f"{case['speedup_x']}x"
                if case.get("speedup_x")
                else "N/A"
            )

            rows.append(
                f"| {label.title()} (`{case['query']}`, "
                f"{document_count} matching docs) "
                f"| ILIKE: `{case['ilike_ms']} ms` "
                f"| GIN FTS: `{gin_value}` "
                f"| `{speedup}` |"
            )

        return rows

    lines = [
        "# Inkwell Benchmark Report",
        "",
        f"Measured automatically by `scripts/benchmark.py` at "
        f"`{env['generated_at_utc']}`.",
        "",
        "## Environment",
        "",
        f"- **Database Dialect:** `{env['dialect']}`",
        f"- **Cache Backend:** `{env['cache_backend']}`",
        f"- **Published Posts:** `{env['published_posts']}` "
        f"(Total rows: `{env['total_posts']}`)",
        f"- **Python Version:** `{env['python_version']}`",
        "",
        "## Measured Results",
        "",
        "| Benchmark | Baseline | Optimized | Speedup |",
        "| --- | ---: | ---: | ---: |",
        *search_rows(),
        f"| Deep Pagination (depth `{pag['offset_depth']}`, "
        f"{pag['timing_scope']}) "
        f"| OFFSET: `{pag['offset_ms']} ms` "
        f"| Keyset: `{pag['keyset_ms']} ms` "
        f"| `{pag_speedup}` |",
        f"| Post Read (end-to-end, includes Redis RTT; "
        f"`{cache['backend']}`) "
        f"| Cold DB: `{cache['cold_db_ms']} ms` "
        f"| Warm Cache: `{cache['warm_cache_ms']} ms` "
        f"| `{cache_speedup}` |",
        "",
        "## Query Plan Notes",
        "",
        f"- Search timing scope: `{search['timing_scope']}`.",
        f"- Pagination timing scope: `{pag['timing_scope']}`; "
        "`EXPLAIN ANALYZE` excludes client/network RTT.",
        "- Redis timing is end-to-end and includes network RTT; "
        "it is not PostgreSQL server execution time.",
        *[
            f"- **{label.title()} ILIKE plan:** "
            f"`{plan_description(case['ilike_plan'])}`; "
            f"**GIN FTS plan:** "
            f"`{plan_description(case['gin_plan'])}`."
            for label, case in cases.items()
        ],
        f"- **Pagination OFFSET plan:** "
        f"`{plan_description(pag['offset_plan'])}`.",
        f"- **Pagination keyset plan:** "
        f"`{plan_description(pag['keyset_plan'])}`.",
        "- ILIKE can win for common terms because `LIMIT 20` may "
        "stop an early sequential scan; selective terms can favor "
        "the GIN index.",
        "",
    ]

    report_path.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


def main() -> None:
    app = create_app()

    with app.app_context():
        dialect = db.session.get_bind().dialect.name
        is_postgres = dialect == "postgresql"

        total_posts = db.session.scalar(
            select(func.count(Post.id))
        ) or 0

        published_posts = (
            db.session.scalar(
                select(func.count(Post.id)).where(
                    Post.status == "published"
                )
            )
            or 0
        )

        backend = cache_service.active_backend()

        search_res = _benchmark_search(is_postgres)
        pagination_res = _benchmark_pagination(
            published_posts,
            is_postgres,
        )
        cache_res = _benchmark_cache()

        output = {
            "environment": {
                "dialect": dialect,
                "cache_backend": backend,
                "total_posts": int(total_posts),
                "published_posts": int(published_posts),
                "python_version": sys.version.split()[0],
                "generated_at_utc": datetime.now(
                    timezone.utc
                ).isoformat(),
            },
            "search": search_res,
            "pagination": pagination_res,
            "cache": cache_res,
        }

        out_dir = ROOT / "docs" / "benchmarks"
        out_dir.mkdir(parents=True, exist_ok=True)

        latest_json = out_dir / "latest.json"
        report_md = out_dir / "REPORT.md"

        latest_json.write_text(
            json.dumps(output, indent=2),
            encoding="utf-8",
        )

        _write_report(output, report_md)

        print(f"Wrote {latest_json} and {report_md}")

        print(
            json.dumps(
                {
                    "dialect": dialect,
                    "cache_backend": backend,
                    "published_posts": published_posts,
                    "search_cases": {
                        key: {
                            "query": value["query"],
                            "ilike_ms": value["ilike_ms"],
                            "gin_ms": value["gin_ms"],
                            "gin_indexes": value["gin_plan"].get(
                                "index_names", []
                            ),
                        }
                        for key, value in search_res["cases"].items()
                    },
                    "pagination_timing_scope": (
                        pagination_res["timing_scope"]
                    ),
                    "offset_ms": pagination_res["offset_ms"],
                    "keyset_ms": pagination_res["keyset_ms"],
                    "cold_db_ms": cache_res["cold_db_ms"],
                    "warm_cache_ms": cache_res["warm_cache_ms"],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
