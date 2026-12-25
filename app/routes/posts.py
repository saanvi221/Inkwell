from flask import Blueprint, abort, g, render_template, request
from sqlalchemy import desc, select

from app.extensions import db
from app.models import Post, Tag
from app.services.auth_utils import (
    get_current_user,
    is_post_owner_or_admin,
    login_required,
    roles_required,
)
from app.services.cache import CacheService, cache_service
from app.services.search import (
    DEFAULT_LIMIT,
    encode_cursor,
    serialize_post_detail,
    serialize_post_summary,
)

posts_bp = Blueprint("posts", __name__)


@posts_bp.get("/")
def index():
    """Render the editorial home feed with versioned cache and keyset cursor."""
    active_tag = (request.args.get("tag") or "").strip().lower()
    page_size = DEFAULT_LIMIT
    cache_key = cache_service.feed_key(page_size, active_tag, "latest")
    cached = cache_service.get_json(cache_key)

    if cached is not None:
        g.cache_status = "HIT"
        g.query_mode = f"{cache_service.backend_label().upper()}-CACHE"
        return render_template(
            "index.html",
            featured_post=cached["featured_post"],
            posts=cached["posts"],
            tags=cached["tags"],
            active_tag=active_tag,
            next_cursor=cached["next_cursor"],
            has_more=cached["has_more"],
        )

    stmt = (
        select(Post)
        .where(Post.status == "published", Post.published_at.is_not(None))
        .order_by(desc(Post.published_at), desc(Post.id))
        .limit(page_size + 1)
    )
    if active_tag:
        stmt = stmt.where(Post.tags.any(Tag.slug == active_tag))

    rows = list(db.session.scalars(stmt).unique().all())
    has_more = len(rows) > page_size
    page_posts = rows[:page_size]

    next_cursor = None
    if has_more and page_posts and page_posts[-1].published_at is not None:
        next_cursor = encode_cursor(page_posts[-1].published_at, page_posts[-1].id)

    tags = [
        {"name": t.name, "slug": t.slug}
        for t in db.session.scalars(select(Tag).order_by(Tag.name.asc()).limit(16)).all()
    ]

    featured_post_obj = None
    grid_post_objs = page_posts
    if page_posts and not active_tag:
        featured_post_obj = next((p for p in page_posts if p.is_featured), page_posts[0])
        grid_post_objs = [p for p in page_posts if p.id != featured_post_obj.id]

    featured_post = serialize_post_summary(featured_post_obj) if featured_post_obj else None
    grid_posts = [serialize_post_summary(p) for p in grid_post_objs]

    g.cache_status = "MISS"
    is_pg = db.session.get_bind().dialect.name == "postgresql"
    g.query_mode = "KEYSET-INDEX" if is_pg else "SQLITE-KEYSET"

    cache_service.set_json(
        cache_key,
        {
            "featured_post": featured_post,
            "posts": grid_posts,
            "tags": tags,
            "next_cursor": next_cursor,
            "has_more": has_more,
        },
        CacheService.FEED_TTL,
    )

    return render_template(
        "index.html",
        featured_post=featured_post,
        posts=grid_posts,
        tags=tags,
        active_tag=active_tag,
        next_cursor=next_cursor,
        has_more=has_more,
    )


@posts_bp.get("/posts/<string:slug>")
def post_detail(slug: str):
    """Render a published article by slug with Redis/SimpleCache post caching."""
    cache_key = cache_service.post_key(slug)
    cached_post = cache_service.get_json(cache_key)

    if cached_post is not None:
        g.cache_status = "HIT"
        g.query_mode = f"{cache_service.backend_label().upper()}-CACHE"
        return render_template("post_detail.html", post=cached_post)

    post_obj = db.session.scalar(
        select(Post).where(Post.slug == slug, Post.status == "published")
    )
    if post_obj is None:
        abort(404)

    serialized = serialize_post_detail(post_obj)
    cache_service.set_json(cache_key, serialized, CacheService.POST_TTL)
    g.cache_status = "MISS"
    g.query_mode = "PK-SLUG"
    return render_template("post_detail.html", post=serialized)


@posts_bp.get("/studio")
@login_required
@roles_required("author", "admin")
def studio():
    """Author Studio workspace listing the author's drafts and published essays."""
    user = get_current_user()
    assert user is not None

    stmt = select(Post).order_by(desc(Post.updated_at), desc(Post.id))
    if user.role != "admin" or request.args.get("scope") != "all":
        stmt = stmt.where(Post.author_id == user.id)

    posts = list(db.session.scalars(stmt.limit(100)).unique().all())
    return render_template("studio_list.html", posts=posts)


@posts_bp.get("/studio/new")
@login_required
@roles_required("author", "admin")
def studio_new():
    """Render the distraction-free split-pane Markdown editor for a new post."""
    return render_template("studio.html", post=None)


@posts_bp.get("/studio/<int:post_id>/edit")
@login_required
@roles_required("author", "admin")
def studio_edit(post_id: int):
    """Render the split-pane editor for an existing post (strict ownership check)."""
    post = db.session.get(Post, post_id)
    if post is None:
        abort(404)
    if not is_post_owner_or_admin(get_current_user(), post):
        abort(403)
    return render_template("studio.html", post=post)
