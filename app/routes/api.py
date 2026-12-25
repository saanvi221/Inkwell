from flask import Blueprint, g, jsonify, request

from app.services.search import DEFAULT_LIMIT, MAX_LIMIT, query_published_posts

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.get("/posts")
def list_posts():
    """Keyset-paginated feed and GIN full-text search endpoint."""
    raw_limit = request.args.get("limit")
    if raw_limit is None or raw_limit == "":
        limit = DEFAULT_LIMIT
    else:
        try:
            limit = int(raw_limit)
        except ValueError:
            return jsonify({"error": "Invalid limit parameter"}), 400
        if limit < 1 or limit > MAX_LIMIT:
            return jsonify({"error": f"limit must be between 1 and {MAX_LIMIT}"}), 400

    cursor = request.args.get("cursor")
    tag = request.args.get("tag")
    q = request.args.get("q")
    sort = (request.args.get("sort") or "latest").strip().lower()

    try:
        payload = query_published_posts(
            limit=limit,
            cursor=cursor,
            tag=tag,
            q=q,
            sort=sort,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    g.query_mode = payload["query_mode"]
    g.cache_status = "BYPASS"
    return jsonify(payload), 200
