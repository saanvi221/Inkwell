from flask import Blueprint, abort, g, render_template, request
from sqlalchemy import desc, select
from sqlalchemy.orm import joinedload, selectinload

from app.extensions import db
from app.models import Bookmark, Post, Tag
from app.services.auth_utils import (
    get_current_user,
    is_post_owner_or_admin,
    login_required,
    record_audit_log,
)
from app.services.cache import CacheService, cache_service
from app.services.db_utils import run_with_db_retry
from app.services.search import (
    DEFAULT_LIMIT,
    encode_cursor,
    serialize_post_detail,
    serialize_post_summary,
)

posts_bp = Blueprint("posts", __name__)


def _user_bookmarked_ids() -> set[int]:
    user = get_current_user()
    if user is None:
        return set()
    rows = db.session.scalars(select(Bookmark.post_id).where(Bookmark.user_id == user.id)).all()
    return set(rows)


@posts_bp.get("/")
def index():
    """Render the editorial home feed with versioned cache and keyset cursor."""
    active_tag = (request.args.get("tag") or "").strip().lower()
    page_size = DEFAULT_LIMIT
    cache_key = cache_service.feed_key(page_size, active_tag, "latest")
    cached = cache_service.get_json(cache_key)
    bookmarked_ids = _user_bookmarked_ids()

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
            bookmarked_ids=bookmarked_ids,
        )

    def _load_feed():
        stmt = (
            select(Post)
            .options(
                joinedload(Post.author),
                selectinload(Post.tags),
                selectinload(Post.links),
            )
            .where(Post.status == "published", Post.published_at.is_not(None))
            .order_by(desc(Post.published_at), desc(Post.id))
            .limit(page_size + 1)
        )
        if active_tag:
            stmt = stmt.where(Post.tags.any(Tag.slug == active_tag))

        rows = list(db.session.scalars(stmt).unique().all())
        tags = [
            {"name": t.name, "slug": t.slug}
            for t in db.session.scalars(select(Tag).order_by(Tag.name.asc()).limit(16)).all()
        ]
        is_pg = db.session.get_bind().dialect.name == "postgresql"
        return rows, tags, is_pg

    rows, tags, is_pg = run_with_db_retry(_load_feed)
    has_more = len(rows) > page_size
    page_posts = rows[:page_size]

    next_cursor = None
    if has_more and page_posts and page_posts[-1].published_at is not None:
        next_cursor = encode_cursor(page_posts[-1].published_at, page_posts[-1].id)

    featured_post_obj = None
    grid_post_objs = page_posts
    if page_posts and not active_tag:
        featured_post_obj = next((p for p in page_posts if p.is_featured), page_posts[0])
        grid_post_objs = [p for p in page_posts if p.id != featured_post_obj.id]

    featured_post = serialize_post_summary(featured_post_obj) if featured_post_obj else None
    grid_posts = [serialize_post_summary(p) for p in grid_post_objs]

    g.cache_status = "MISS"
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
        bookmarked_ids=bookmarked_ids,
    )


@posts_bp.get("/posts/<string:slug>")
def post_detail(slug: str):
    """Render a published article by slug with Redis/SimpleCache post caching."""
    cache_key = cache_service.post_key(slug)
    cached_post = cache_service.get_json(cache_key)
    user = get_current_user()

    if cached_post is not None:
        g.cache_status = "HIT"
        g.query_mode = f"{cache_service.backend_label().upper()}-CACHE"
        is_bookmarked = (
            user is not None
            and db.session.scalar(
                select(Bookmark.id).where(
                    Bookmark.user_id == user.id, Bookmark.post_id == cached_post["id"]
                )
            )
            is not None
        )
        can_manage = user is not None and (
            cached_post.get("author_id") == user.id or user.role == "admin"
        )
        return render_template(
            "post_detail.html",
            post=cached_post,
            is_bookmarked=is_bookmarked,
            can_manage=can_manage,
        )

    def _load_post():
        return db.session.scalar(
            select(Post)
            .options(
                joinedload(Post.author),
                selectinload(Post.tags),
                selectinload(Post.links),
            )
            .where(Post.slug == slug, Post.status == "published")
        )

    post_obj = run_with_db_retry(_load_post)
    if post_obj is None:
        abort(404)

    serialized = serialize_post_detail(post_obj)
    cache_service.set_json(cache_key, serialized, CacheService.POST_TTL)
    g.cache_status = "MISS"
    g.query_mode = "PK-SLUG"

    is_bookmarked = (
        user is not None
        and db.session.scalar(
            select(Bookmark.id).where(Bookmark.user_id == user.id, Bookmark.post_id == post_obj.id)
        )
        is not None
    )
    can_manage = is_post_owner_or_admin(user, post_obj)
    return render_template(
        "post_detail.html",
        post=serialized,
        is_bookmarked=is_bookmarked,
        can_manage=can_manage,
    )


@posts_bp.get("/bookmarks")
@login_required
def bookmarks():
    """Display the authenticated user's Reading List."""
    user = get_current_user()
    assert user is not None
    rows = list(
        db.session.scalars(
            select(Bookmark)
            .options(joinedload(Bookmark.post).joinedload(Post.author))
            .where(Bookmark.user_id == user.id)
            .order_by(desc(Bookmark.created_at), desc(Bookmark.id))
            .limit(100)
        )
        .unique()
        .all()
    )
    saved_posts = [serialize_post_summary(b.post) for b in rows if b.post.status == "published"]
    return render_template("bookmarks.html", posts=saved_posts)


@posts_bp.get("/studio")
@login_required
def studio():
    """Author Studio workspace listing the user's drafts and published essays."""
    user = get_current_user()
    assert user is not None

    stmt = (
        select(Post)
        .options(selectinload(Post.tags), selectinload(Post.links))
        .order_by(desc(Post.updated_at), desc(Post.id))
    )
    if user.role != "admin" or request.args.get("scope") != "all":
        stmt = stmt.where(Post.author_id == user.id)

    posts = list(db.session.scalars(stmt.limit(100)).unique().all())
    return render_template("studio_list.html", posts=posts)


@posts_bp.get("/studio/new")
@login_required
def studio_new():
    """Render the distraction-free split-pane Markdown editor for a new post."""
    return render_template("studio.html", post=None)


@posts_bp.get("/studio/<int:post_id>/edit")
@login_required
def studio_edit(post_id: int):
    """Render the split-pane editor for an existing post (strict ownership check)."""
    user = get_current_user()
    assert user is not None

    post = db.session.get(Post, post_id)
    if post is None:
        abort(404)
    if not is_post_owner_or_admin(user, post):
        record_audit_log(
            action="security.idor_attempt",
            target_type="post",
            target_id=post_id,
            details=f"Blocked unauthorized studio edit view by @{user.username}",
        )
        db.session.commit()
        abort(403)
    return render_template("studio.html", post=post)
