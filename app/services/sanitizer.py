import math
import re
from urllib.parse import urlparse

import markdown
import nh3
from sqlalchemy import select

from app.extensions import db
from app.models import Post

ALLOWED_TAGS = {
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "p",
    "br",
    "hr",
    "blockquote",
    "pre",
    "code",
    "em",
    "strong",
    "del",
    "s",
    "ul",
    "ol",
    "li",
    "a",
    "img",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "span",
    "div",
}

ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title", "width", "height"},
    "code": {"class"},
    "th": {"align"},
    "td": {"align"},
    "h1": {"id"},
    "h2": {"id"},
    "h3": {"id"},
    "h4": {"id"},
    "h5": {"id"},
    "h6": {"id"},
    "div": {"class"},
}

URL_SCHEMES = {"http", "https"}


def render_sanitized_markdown(markdown_text: str) -> str:
    """Render Markdown to HTML and sanitize strictly with nh3."""
    raw_md = markdown_text or ""
    rendered = markdown.markdown(
        raw_md,
        extensions=["fenced_code", "tables", "toc"],
        output_format="html",
    )
    return nh3.clean(
        rendered,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=URL_SCHEMES,
        link_rel="noopener noreferrer",
    )


def calculate_reading_time_min(markdown_text: str) -> int:
    """Estimate reading time in minutes at ~200 words per minute."""
    words = re.findall(r"\b\w+\b", markdown_text or "")
    if not words:
        return 1
    return max(1, math.ceil(len(words) / 200))


def validate_cover_url(url: str | None) -> str | None:
    """Validate that a cover image URL uses http:// or https://, or return None."""
    cleaned = (url or "").strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in URL_SCHEMES or not parsed.netloc:
        raise ValueError("Cover URL must start with http:// or https://")
    if len(cleaned) > 500:
        raise ValueError("Cover URL must be 500 characters or fewer")
    return cleaned


def slugify(text: str) -> str:
    """Convert arbitrary text into a URL-safe lowercase slug."""
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return base[:200] or "untitled"


def generate_unique_slug(title: str, exclude_post_id: int | None = None) -> str:
    """Generate a collision-safe unique slug against existing Post rows."""
    base = slugify(title)
    candidate = base
    suffix = 2
    while True:
        stmt = select(Post.id).where(Post.slug == candidate)
        if exclude_post_id is not None:
            stmt = stmt.where(Post.id != exclude_post_id)
        existing_id = db.session.scalar(stmt)
        if existing_id is None:
            return candidate
        candidate = f"{base[:190]}-{suffix}"
        suffix += 1


def extract_excerpt(markdown_text: str, explicit_excerpt: str | None = None) -> str:
    """Return a clean plain-text excerpt from explicit input or markdown body."""
    if explicit_excerpt and explicit_excerpt.strip():
        return explicit_excerpt.strip()[:500]
    plain = re.sub(r"```[\s\S]*?```", " ", markdown_text or "")
    plain = re.sub(r"[#*_`>\[\]()!|-]", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) <= 220:
        return plain
    return plain[:217].rstrip() + "..."


def normalize_tag_names(raw_tags: list[str] | str | None) -> list[str]:
    """Normalize comma-separated or list tags into unique display names."""
    if raw_tags is None:
        return []
    if isinstance(raw_tags, str):
        parts = raw_tags.split(",")
    else:
        parts = [str(item) for item in raw_tags]

    seen_slugs: set[str] = set()
    cleaned: list[str] = []
    for raw in parts:
        name = re.sub(r"\s+", " ", raw).strip()[:50]
        if not name:
            continue
        slug = slugify(name)[:60]
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        cleaned.append(name)
        if len(cleaned) >= 8:
            break
    return cleaned
