from flask import Blueprint, abort, render_template, request
from sqlalchemy import desc, select

from app.extensions import db
from app.models import Post, Tag
from app.services.search import DEFAULT_LIMIT, encode_cursor

posts_bp = Blueprint("posts", __name__)


@posts_bp.get("/")
def index():
    """Render the editorial home feed with optional tag filtering and initial keyset cursor."""
    active_tag = (request.args.get("tag") or "").strip().lower()
    page_size = DEFAULT_LIMIT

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

    tags = list(db.session.scalars(select(Tag).order_by(Tag.name.asc()).limit(16)).all())

    featured_post = None
    grid_posts = page_posts
    if page_posts and not active_tag:
        featured_post = next((p for p in page_posts if p.is_featured), page_posts[0])
        grid_posts = [p for p in page_posts if p.id != featured_post.id]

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
    """Render a published article by its unique slug."""
    post = db.session.scalar(
        select(Post).where(Post.slug == slug, Post.status == "published")
    )
    if post is None:
        abort(404)

    related_posts = list(
        db.session.scalars(
            select(Post)
            .where(Post.status == "published", Post.id != post.id)
            .order_by(desc(Post.published_at), desc(Post.id))
            .limit(3)
        )
        .unique()
        .all()
    )
    return render_template("post_detail.html", post=post, related_posts=related_posts)
