from flask import Blueprint, g, jsonify, request, url_for
from sqlalchemy import select

from app.extensions import db
from app.models import Bookmark, Post, PostLink, Tag, utcnow
from app.services.auth_utils import (
    get_current_user,
    is_post_owner_or_admin,
    login_required,
    record_audit_log,
)
from app.services.cache import CacheService, cache_service
from app.services.db_utils import run_with_db_retry
from app.services.sanitizer import (
    calculate_reading_time_min,
    extract_excerpt,
    generate_unique_slug,
    normalize_tag_names,
    render_sanitized_markdown,
    slugify,
    validate_cover_url,
)
from app.services.search import DEFAULT_LIMIT, MAX_LIMIT, query_published_posts
from app.services.urls import validate_post_links

api_bp = Blueprint("api", __name__, url_prefix="/api")

VALID_POST_STATUSES = {"draft", "published", "archived"}


def _sync_post_tags(post: Post, raw_tags: list[str] | str | None) -> None:
    names = normalize_tag_names(raw_tags)
    tag_objs: list[Tag] = []
    for name in names:
        t_slug = slugify(name)[:60]
        tag = db.session.scalar(select(Tag).where(Tag.slug == t_slug))
        if tag is None:
            tag = Tag(name=name, slug=t_slug)
            db.session.add(tag)
            db.session.flush()
        tag_objs.append(tag)
    post.tags = tag_objs


def _sync_post_links(post: Post, raw_links: object) -> None:
    cleaned = validate_post_links(raw_links)
    post.links = [
        PostLink(
            label=item["label"],
            url=item["url"],
            domain=item["domain"],
            sort_order=item["sort_order"],
        )
        for item in cleaned
    ]


@api_bp.get("/posts")
def list_posts():
    """Keyset-paginated feed and GIN full-text search endpoint with versioned caching."""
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
    q = (request.args.get("q") or "").strip()
    sort = (request.args.get("sort") or "latest").strip().lower()

    if sort not in {"latest", "oldest"}:
        return jsonify({"error": "Invalid sort parameter; expected 'latest' or 'oldest'"}), 400

    if not cursor and not q:
        cache_key = cache_service.feed_key(limit, tag, sort)
        cached = cache_service.get_json(cache_key)
        if cached is not None:
            g.cache_status = "HIT"
            g.query_mode = f"{cache_service.backend_label().upper()}-CACHE"
            return jsonify(cached), 200

    try:
        payload = run_with_db_retry(
            lambda: query_published_posts(
                limit=limit,
                cursor=cursor,
                tag=tag,
                q=q,
                sort=sort,
            )
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    g.query_mode = payload["query_mode"]
    if not cursor and not q:
        cache_key = cache_service.feed_key(limit, tag, sort)
        cache_service.set_json(cache_key, payload, CacheService.FEED_TTL)
        g.cache_status = "MISS"
    else:
        g.cache_status = "BYPASS"

    return jsonify(payload), 200


@api_bp.post("/preview")
@login_required
def preview_markdown():
    """Render and nh3-sanitize Markdown for the live Studio preview."""
    data = request.get_json(silent=True) or {}
    md = str(data.get("markdown") or "")
    clean_html = render_sanitized_markdown(md)
    reading_time = calculate_reading_time_min(md)
    g.cache_status = "BYPASS"
    g.query_mode = "NH3-PREVIEW"
    return jsonify({"html": clean_html, "reading_time_minutes": reading_time}), 200


@api_bp.post("/posts")
@login_required
def create_post():
    """Create a new draft or published post with strict nh3 sanitization and safe links."""
    user = get_current_user()
    assert user is not None

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    subtitle = (data.get("subtitle") or "").strip() or None
    cover_alt = (data.get("cover_alt") or "").strip()[:240] or None
    body_markdown = (data.get("body_markdown") or "").strip()
    status = (data.get("status") or "draft").strip().lower()
    raw_cover = data.get("cover_url") if "cover_url" in data else data.get("cover_image_url")

    if len(title) < 3 or len(title) > 200:
        return jsonify({"error": "Title must be between 3 and 200 characters."}), 400
    if not body_markdown:
        return jsonify({"error": "Article body cannot be empty."}), 400
    if status not in {"draft", "published"}:
        return jsonify({"error": "Status must be 'draft' or 'published'."}), 400

    try:
        cover_url = validate_cover_url(raw_cover)
        cleaned_links = validate_post_links(data.get("links"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    body_html = render_sanitized_markdown(body_markdown)
    excerpt = extract_excerpt(body_markdown, data.get("excerpt"))
    reading_time = calculate_reading_time_min(body_markdown)
    slug = generate_unique_slug(title)

    post = Post(
        author_id=user.id,
        title=title,
        subtitle=subtitle[:300] if subtitle else None,
        excerpt=excerpt,
        cover_image_url=cover_url,
        cover_alt=cover_alt,
        slug=slug,
        body_markdown=body_markdown,
        body_html=body_html,
        status=status,
        reading_time_minutes=reading_time,
        published_at=utcnow() if status == "published" else None,
    )
    post.links = [
        PostLink(
            label=item["label"],
            url=item["url"],
            domain=item["domain"],
            sort_order=item["sort_order"],
        )
        for item in cleaned_links
    ]
    db.session.add(post)
    db.session.flush()
    _sync_post_tags(post, data.get("tags"))
    record_audit_log(
        action="post.create",
        target_type="post",
        target_id=post.id,
        details=f"Created {post.status} post '{post.title}' ({post.slug})",
    )
    db.session.commit()
    cache_service.invalidate_post(post.slug)

    return (
        jsonify(
            {
                "id": post.id,
                "slug": post.slug,
                "status": post.status,
                "body_html": post.body_html,
                "reading_time_minutes": post.reading_time_minutes,
                "link_count": len(post.links),
                "edit_url": url_for("posts.studio_edit", post_id=post.id),
                "view_url": url_for("posts.post_detail", slug=post.slug),
            }
        ),
        201,
    )


@api_bp.put("/posts/<int:post_id>")
@login_required
def update_post(post_id: int):
    """Update an existing post (strict ownership or admin enforced)."""
    user = get_current_user()
    assert user is not None

    post = db.session.get(Post, post_id)
    if post is None:
        return jsonify({"error": "Post not found"}), 404
    if not is_post_owner_or_admin(user, post):
        record_audit_log(
            action="security.idor_attempt",
            target_type="post",
            target_id=post_id,
            details=f"Blocked unauthorized post update by @{user.username}",
        )
        db.session.commit()
        return jsonify({"error": "Forbidden"}), 403

    data = request.get_json(silent=True) or {}
    old_slug = post.slug

    if "title" in data:
        title = (data.get("title") or "").strip()
        if len(title) < 3 or len(title) > 200:
            return jsonify({"error": "Title must be between 3 and 200 characters."}), 400
        post.title = title

    if "subtitle" in data:
        sub = (data.get("subtitle") or "").strip()
        post.subtitle = sub[:300] if sub else None

    if "cover_alt" in data:
        post.cover_alt = (data.get("cover_alt") or "").strip()[:240] or None

    if "body_markdown" in data:
        md = (data.get("body_markdown") or "").strip()
        if not md:
            return jsonify({"error": "Article body cannot be empty."}), 400
        post.body_markdown = md
        post.body_html = render_sanitized_markdown(md)
        post.reading_time_minutes = calculate_reading_time_min(md)
        if "excerpt" not in data:
            post.excerpt = extract_excerpt(md, None)

    if "excerpt" in data:
        post.excerpt = extract_excerpt(post.body_markdown, data.get("excerpt"))

    if "cover_url" in data or "cover_image_url" in data:
        raw_cover = data.get("cover_url") if "cover_url" in data else data.get("cover_image_url")
        try:
            post.cover_image_url = validate_cover_url(raw_cover)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    if "links" in data:
        try:
            _sync_post_links(post, data.get("links"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    if "status" in data:
        new_status = (data.get("status") or "").strip().lower()
        if new_status not in VALID_POST_STATUSES:
            return jsonify({"error": "Invalid post status"}), 400
        post.status = new_status
        if new_status == "published" and post.published_at is None:
            post.published_at = utcnow()

    if "tags" in data:
        _sync_post_tags(post, data.get("tags"))

    record_audit_log(
        action="post.update",
        target_type="post",
        target_id=post.id,
        details=f"Updated post '{post.title}' ({post.status})",
    )
    db.session.commit()
    cache_service.invalidate_post(old_slug, post.slug)

    return (
        jsonify(
            {
                "id": post.id,
                "slug": post.slug,
                "status": post.status,
                "body_html": post.body_html,
                "reading_time_minutes": post.reading_time_minutes,
                "link_count": len(post.links),
                "edit_url": url_for("posts.studio_edit", post_id=post.id),
                "view_url": url_for("posts.post_detail", slug=post.slug),
            }
        ),
        200,
    )


@api_bp.delete("/posts/<int:post_id>")
@login_required
def delete_post(post_id: int):
    """Delete a post (strict ownership or admin enforced) and invalidate caches."""
    user = get_current_user()
    assert user is not None

    post = db.session.get(Post, post_id)
    if post is None:
        return jsonify({"error": "Post not found"}), 404
    if not is_post_owner_or_admin(user, post):
        record_audit_log(
            action="security.idor_attempt",
            target_type="post",
            target_id=post_id,
            details=f"Blocked unauthorized post delete by @{user.username}",
        )
        db.session.commit()
        return jsonify({"error": "Forbidden"}), 403

    old_slug = post.slug
    title = post.title
    db.session.delete(post)
    record_audit_log(
        action="post.delete",
        target_type="post",
        target_id=post_id,
        details=f"Deleted post '{title}' ({old_slug})",
    )
    db.session.commit()
    cache_service.invalidate_post(old_slug)

    return jsonify({"deleted": True, "id": post_id}), 200


@api_bp.post("/bookmarks/<int:post_id>")
@login_required
def toggle_bookmark(post_id: int):
    """Toggle a published post in the current user's Reading List."""
    user = get_current_user()
    assert user is not None

    post = db.session.get(Post, post_id)
    if post is None or post.status != "published":
        return jsonify({"error": "Post not found"}), 404

    existing = db.session.scalar(
        select(Bookmark).where(Bookmark.user_id == user.id, Bookmark.post_id == post_id)
    )
    if existing is not None:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({"bookmarked": False, "post_id": post_id}), 200

    db.session.add(Bookmark(user_id=user.id, post_id=post_id))
    db.session.commit()
    return jsonify({"bookmarked": True, "post_id": post_id}), 200
