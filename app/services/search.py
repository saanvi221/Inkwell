import base64
import html
import re
import time
from datetime import datetime, timezone

import nh3
from sqlalchemy import asc, desc, func, literal_column, or_, select, tuple_
from sqlalchemy.orm import joinedload, selectinload

from app.extensions import db
from app.models import Post, Tag

DEFAULT_LIMIT = 12
MAX_LIMIT = 30


def encode_cursor(published_at: datetime, post_id: int) -> str:
    """Encode (published_at, id) into a URL-safe base64 keyset cursor."""
    ts = published_at
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    payload = f"{ts.isoformat()}|{post_id}".encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    """Decode a base64 keyset cursor into (published_at, id) or raise ValueError."""
    if not cursor or len(cursor) > 256:
        raise ValueError("Invalid cursor")
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_str, id_str = raw.split("|", 1)
        ts = datetime.fromisoformat(ts_str)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        post_id = int(id_str)
        if post_id <= 0:
            raise ValueError("Invalid cursor id")
        return ts, post_id
    except Exception as exc:
        raise ValueError("Invalid cursor") from exc


def _sanitize_mark_snippet(raw_snippet: str) -> str:
    """Ensure snippets only ever allow <mark> tags."""
    return nh3.clean(raw_snippet or "", tags={"mark"}, attributes={})


def _build_sqlite_snippet(post: Post, query_text: str) -> str:
    source = post.excerpt or post.subtitle or post.body_markdown or ""
    clean_source = re.sub(r"[#*_`>\[\]()!]", " ", source)
    clean_source = re.sub(r"\s+", " ", clean_source).strip()
    snippet = clean_source[:200] + ("..." if len(clean_source) > 200 else "")
    escaped = html.escape(snippet)
    tokens = [re.escape(tok) for tok in re.findall(r"\w+", query_text) if len(tok) >= 2]
    if not tokens:
        return escaped
    pattern = re.compile(r"(" + "|".join(tokens[:5]) + r")", re.IGNORECASE)
    return _sanitize_mark_snippet(pattern.sub(r"<mark>\1</mark>", escaped))


def serialize_post_summary(post: Post, snippet: str | None = None) -> dict:
    """Serialize a Post row for /api/posts JSON responses."""
    published_iso = post.published_at.isoformat() if post.published_at else None
    published_label = post.published_at.strftime("%b %d, %Y") if post.published_at else ""
    links = [
        {"id": lnk.id, "label": lnk.label, "url": lnk.url, "domain": lnk.domain}
        for lnk in (post.links or [])
    ]
    return {
        "id": post.id,
        "author_id": post.author_id,
        "title": post.title,
        "slug": post.slug,
        "subtitle": post.subtitle,
        "excerpt": post.excerpt or post.subtitle or "",
        "snippet": snippet,
        "cover_image_url": post.cover_image_url,
        "cover_alt": post.cover_alt or post.title,
        "reading_time_minutes": post.reading_time_minutes,
        "published_at": published_iso,
        "published_label": published_label,
        "author": {
            "id": post.author.id,
            "username": post.author.username,
            "display_name": post.author.display_name,
        },
        "tags": [{"name": t.name, "slug": t.slug} for t in post.tags],
        "links": links,
        "link_count": len(links),
    }


def serialize_post_detail(post: Post) -> dict:
    """Serialize a full Post row for cached post detail rendering."""
    data = serialize_post_summary(post)
    data["body_html"] = post.body_html
    data["published_long_label"] = (
        post.published_at.strftime("%B %d, %Y") if post.published_at else ""
    )
    return data


def query_published_posts(
    *,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    sort: str = "latest",
) -> dict:
    """Fetch published posts using keyset pagination and GIN FTS (or SQLite fallback)."""
    t0 = time.perf_counter()

    if sort not in {"latest", "oldest"}:
        raise ValueError("Invalid sort parameter; expected 'latest' or 'oldest'")

    limit = max(1, min(limit, MAX_LIMIT))
    tag_slug = (tag or "").strip().lower()
    query_text = (q or "").strip()

    cursor_pair: tuple[datetime, int] | None = None
    if cursor:
        cursor_pair = decode_cursor(cursor)

    dialect_name = db.session.get_bind().dialect.name
    is_postgres = dialect_name == "postgresql"

    stmt = (
        select(Post)
        .options(
            joinedload(Post.author),
            selectinload(Post.tags),
            selectinload(Post.links),
        )
        .where(Post.status == "published", Post.published_at.is_not(None))
    )

    if tag_slug:
        stmt = stmt.where(Post.tags.any(Tag.slug == tag_slug))

    if cursor_pair is not None:
        cursor_ts, cursor_id = cursor_pair
        if sort == "oldest":
            stmt = stmt.where(tuple_(Post.published_at, Post.id) > (cursor_ts, cursor_id))
        else:
            stmt = stmt.where(tuple_(Post.published_at, Post.id) < (cursor_ts, cursor_id))

    snippets_by_id: dict[int, str] = {}

    if query_text:
        if is_postgres:
            query_mode = "GIN-FTS"
            fts_expr = literal_column(
                "coalesce(title, '') || ' ' || coalesce(excerpt, '') || ' ' || coalesce(body_html, '')"
            )
            ts_vector = func.to_tsvector("english", fts_expr)
            ts_query = func.websearch_to_tsquery("english", query_text)
            rank_expr = func.ts_rank_cd(ts_vector, ts_query)
            headline_source = literal_column(
                "coalesce(title, '') || ' — ' || coalesce(excerpt, '') || ' ' || coalesce(body_markdown, '')"
            )
            headline_expr = func.ts_headline(
                "english",
                headline_source,
                ts_query,
                "StartSel=<mark>, StopSel=</mark>, MaxWords=26, MinWords=10, ShortWord=2, HighlightAll=false",
            )

            stmt = stmt.where(ts_vector.op("@@")(ts_query))
            stmt = stmt.add_columns(headline_expr.label("headline"))

            if cursor_pair is None:
                stmt = stmt.order_by(desc(rank_expr), desc(Post.published_at), desc(Post.id))
            elif sort == "oldest":
                stmt = stmt.order_by(asc(Post.published_at), asc(Post.id))
            else:
                stmt = stmt.order_by(desc(Post.published_at), desc(Post.id))

            rows = db.session.execute(stmt.limit(limit + 1)).unique().all()
            has_more = len(rows) > limit
            trimmed = rows[:limit]
            posts = []
            for post_obj, headline in trimmed:
                posts.append(post_obj)
                snippets_by_id[post_obj.id] = _sanitize_mark_snippet(headline)
        else:
            query_mode = "SQLITE-FALLBACK"
            escaped_q = query_text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like_pattern = f"%{escaped_q}%"
            stmt = stmt.where(
                or_(
                    Post.title.ilike(like_pattern, escape="\\"),
                    Post.excerpt.ilike(like_pattern, escape="\\"),
                    Post.body_markdown.ilike(like_pattern, escape="\\"),
                )
            )
            if sort == "oldest":
                stmt = stmt.order_by(asc(Post.published_at), asc(Post.id))
            else:
                stmt = stmt.order_by(desc(Post.published_at), desc(Post.id))

            rows = list(db.session.scalars(stmt.limit(limit + 1)).unique().all())
            has_more = len(rows) > limit
            posts = rows[:limit]
            for post_obj in posts:
                snippets_by_id[post_obj.id] = _build_sqlite_snippet(post_obj, query_text)
    else:
        query_mode = "KEYSET-INDEX" if is_postgres else "SQLITE-KEYSET"
        if sort == "oldest":
            stmt = stmt.order_by(asc(Post.published_at), asc(Post.id))
        else:
            stmt = stmt.order_by(desc(Post.published_at), desc(Post.id))

        rows = list(db.session.scalars(stmt.limit(limit + 1)).unique().all())
        has_more = len(rows) > limit
        posts = rows[:limit]

    next_cursor = None
    if has_more and posts and posts[-1].published_at is not None:
        next_cursor = encode_cursor(posts[-1].published_at, posts[-1].id)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    items = [
        serialize_post_summary(post_obj, snippet=snippets_by_id.get(post_obj.id))
        for post_obj in posts
    ]

    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": has_more,
        "query_mode": query_mode,
        "elapsed_ms": elapsed_ms,
    }
