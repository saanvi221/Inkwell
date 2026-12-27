import json
from pathlib import Path

from flask import Blueprint, current_app, render_template

benchmarks_bp = Blueprint("benchmarks", __name__)


@benchmarks_bp.get("/benchmarks")
def index():
    """Render measured benchmark outputs from docs/benchmarks/latest.json."""
    json_path = Path(current_app.root_path).parent / "docs" / "benchmarks" / "latest.json"
    report = None
    raw_explain_json = ""

    if json_path.exists():
        try:
            report = json.loads(json_path.read_text(encoding="utf-8"))
            search_data = report.get("search") or {}
            if isinstance(search_data.get("cases"), dict) and search_data["cases"]:
                raw_payload = {
                    "search_cases": {
                        name: {
                            "ilike_plan": case.get("ilike_plan"),
                            "gin_plan": case.get("gin_plan"),
                        }
                        for name, case in search_data["cases"].items()
                    },
                    "pagination": {
                        "offset_plan": (report.get("pagination") or {}).get("offset_plan"),
                        "keyset_plan": (report.get("pagination") or {}).get("keyset_plan"),
                    },
                }
            else:
                raw_payload = {
                    "ilike_plan": search_data.get("ilike_plan"),
                    "gin_plan": search_data.get("gin_plan"),
                    "offset_plan": (report.get("pagination") or {}).get("offset_plan"),
                    "keyset_plan": (report.get("pagination") or {}).get("keyset_plan"),
                }
            raw_explain_json = json.dumps(raw_payload, indent=2)
        except Exception:
            report = None

    return render_template(
        "benchmarks.html",
        report=report,
        vm=_build_benchmark_vm(report),
        raw_explain_json=raw_explain_json,
    )

def _plan_label(plan: dict | None) -> str:
    if not isinstance(plan, dict):
        return "—"
    nodes = plan.get("plan_nodes") or ([plan["node_type"]] if plan.get("node_type") else [])
    idx = plan.get("index_names") or []
    base = " → ".join(nodes) if nodes else "—"
    return f"{base}; {', '.join(idx)}" if idx else f"{base}; no index"


def _build_benchmark_vm(report: dict | None) -> dict | None:
    if not isinstance(report, dict) or not report:
        return None

    env = report.get("environment") or report.get("env") or report
    search = report.get("search") or {}
    pag = report.get("pagination") or {}
    cache = report.get("cache") or {}

    search_cases = []
    if isinstance(search.get("cases"), dict) and search["cases"]:
        for key, item in search["cases"].items():
            ilike_ms = float(item.get("ilike_ms") or 0.0)
            gin_ms = float(item.get("gin_ms") or 0.0)
            speedup = item.get("speedup_x")
            if speedup is None and gin_ms > 0:
                speedup = round(ilike_ms / gin_ms, 2)
            search_cases.append({
                "key": key,
                "label": key.title(),
                "query": item.get("query", ""),
                "matching_documents": item.get("matching_documents"),
                "ilike_ms": ilike_ms,
                "gin_ms": gin_ms,
                "speedup_x": speedup,
                "ilike_plan": _plan_label(item.get("ilike_plan")),
                "gin_plan": _plan_label(item.get("gin_plan")),
            })
    elif "ilike_ms" in search or "gin_ms" in search:
        ilike_ms = float(search.get("ilike_ms") or 0.0)
        gin_ms = float(search.get("gin_ms") or 0.0)
        search_cases.append({
            "key": "default",
            "label": "Search",
            "query": search.get("query", ""),
            "matching_documents": search.get("matching_documents"),
            "ilike_ms": ilike_ms,
            "gin_ms": gin_ms,
            "speedup_x": search.get("speedup_x") or (round(ilike_ms / gin_ms, 2) if gin_ms > 0 else None),
            "ilike_plan": _plan_label(search.get("ilike_plan")),
            "gin_plan": _plan_label(search.get("gin_plan")),
        })

    offset_ms = float(
        pag.get("offset_ms")
        or pag.get("offset_execution_ms")
        or (pag.get("offset_plan") or {}).get("execution_time_ms")
        or 0.0
    )
    keyset_ms = float(
        pag.get("keyset_ms")
        or pag.get("keyset_execution_ms")
        or (pag.get("keyset_plan") or {}).get("execution_time_ms")
        or 0.0
    )
    pag_speedup = pag.get("speedup_x")
    if pag_speedup is None and keyset_ms > 0:
        pag_speedup = round(offset_ms / keyset_ms, 2)

    cold_ms = float(cache.get("cold_db_ms") or cache.get("cold_ms") or cache.get("db_ms") or 0.0)
    warm_ms = float(cache.get("warm_cache_ms") or cache.get("warm_ms") or cache.get("cache_ms") or 0.0)
    cache_speedup = cache.get("speedup_x")
    if cache_speedup is None and warm_ms > 0:
        cache_speedup = round(cold_ms / warm_ms, 2)

    return {
        "measured_at": (
            report.get("measured_at")
            or report.get("generated_at")
            or env.get("generated_at_utc")
            or env.get("measured_at")
            or ""
        ),
        "dialect": env.get("dialect") or env.get("db_dialect") or "unknown",
        "cache_backend": env.get("cache_backend") or cache.get("backend") or report.get("cache_backend") or "unknown",
        "published_posts": env.get("published_posts") or env.get("post_count") or report.get("published_posts") or 0,
        "total_posts": env.get("total_rows") or env.get("total_posts") or report.get("total_rows") or env.get("published_posts") or 0,
        "python_version": env.get("python_version") or "unknown",
        "search_mode": search.get("mode") or "unknown",
        "search_timing_scope": search.get("timing_scope") or "server_execution_time",
        "search_cases": search_cases,
        "pagination": {
            "depth": pag.get("depth") or pag.get("offset") or 4000,
            "timing_scope": pag.get("timing_scope") or "server_execution_time",
            "offset_ms": offset_ms,
            "keyset_ms": keyset_ms,
            "speedup_x": pag_speedup,
            "offset_plan": _plan_label(pag.get("offset_plan")),
            "keyset_plan": _plan_label(pag.get("keyset_plan")),
        },
        "cache": {
            "cold_ms": cold_ms,
            "warm_ms": warm_ms,
            "speedup_x": cache_speedup,
            "note": "End-to-end latency including network RTT.",
        },
    }

