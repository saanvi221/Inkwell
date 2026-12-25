from flask import Blueprint, abort, render_template, request
from sqlalchemy import desc, select

from app.extensions import db
from app.models import Post, Tag

posts_bp = Blueprint("posts", __name__)


@posts_bp.get("/")
def index():
    """Render the editorial home feed with optional tag filtering."""
    active_tag = (request.args.get("tag") or "").strip().lower()

    stmt = (
        select(Post)
        .where(Post.status == "published")
        .order_by(desc(Post.published_at), desc(Post.id))
        .limit(25)
    )
    if active_tag:
        stmt = stmt.where(Post.tags.any(Tag.slug == active_tag))

    posts = list(db.session.scalars(stmt).unique().all())
    tags = list(db.session.scalars(select(Tag).order_by(Tag.name.asc()).limit(16)).all())

    featured_post = None
    grid_posts = posts
    if posts and not active_tag:
        featured_post = next((p for p in posts if p.is_featured), posts[0])
        grid_posts = [p for p in posts if p.id != featured_post.id]

    return render_template(
        "index.html",
        featured_post=featured_post,
        posts=grid_posts,
        tags=tags,
        active_tag=active_tag,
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
