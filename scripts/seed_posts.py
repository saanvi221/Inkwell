import argparse
import os
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from faker import Faker
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import AuditLog, Post, PostTag, Tag, User  # noqa: E402
from app.services.cache import cache_service  # noqa: E402
from app.services.sanitizer import (  # noqa: E402
    calculate_reading_time_min,
    extract_excerpt,
    render_sanitized_markdown,
    slugify,
)

CURATED_TAGS = [
    "Backend",
    "PostgreSQL",
    "Redis",
    "Distributed Systems",
    "Algorithms",
    "Security",
    "UI/UX",
    "Python",
    "JavaScript",
    "DevOps",
]

TITLE_TEMPLATES = [
    "Designing {topic} for Predictable Tail Latency",
    "Why {topic} Matters at 50k Requests Per Second",
    "Inside {topic}: Trade-offs, Failure Modes, and Benchmarks",
    "Practical Patterns for {topic} in Production Systems",
    "From Naive Queries to {topic}: An Engineering Postmortem",
    "Understanding {topic} Without Magic Abstractions",
    "Hardening {topic} Against Real-World Traffic Spikes",
    "Notes on Building Observable {topic} Pipelines",
]


def _ensure_tags() -> list[Tag]:
    tags: list[Tag] = []
    for name in CURATED_TAGS:
        t_slug = slugify(name)
        tag = db.session.scalar(select(Tag).where(Tag.slug == t_slug))
        if tag is None:
            tag = Tag(name=name, slug=t_slug)
            db.session.add(tag)
            db.session.flush()
        tags.append(tag)
    db.session.commit()
    return tags


def _ensure_demo_accounts(fake: Faker, total_authors: int) -> list[User]:
    accounts_spec = [
        ("admin_demo", "admin@inkwell.local", "Inkwell Admin", "admin", "SEED_ADMIN_PASSWORD"),
        ("author_one", "author1@inkwell.local", "Elena Vance", "author", "SEED_AUTHOR_PASSWORD"),
        ("author_two", "author2@inkwell.local", "Marcus Chen", "author", "SEED_AUTHOR_PASSWORD"),
        ("reader_demo", "reader@inkwell.local", "Samir Patel", "reader", "SEED_READER_PASSWORD"),
    ]

    recorded_creds: list[str] = []
    author_users: list[User] = []

    for username, email, display_name, role, env_key in accounts_spec:
        user = db.session.scalar(select(User).where(User.username == username))
        if user is None:
            password = (os.environ.get(env_key) or "").strip() or secrets.token_urlsafe(14)
            user = User(
                username=username,
                email=email,
                display_name=display_name,
                bio=fake.sentence(nb_words=14),
                role=role,
                is_active=True,
            )
            user.set_password(password)
            db.session.add(user)
            recorded_creds.append(f"{role.upper()} | username={username} | email={email} | password={password}")
        if role in {"author", "admin"}:
            author_users.append(user)

    # Create additional seeded authors up to total_authors
    extra_needed = max(0, total_authors - len(author_users))
    for i in range(1, extra_needed + 1):
        uname = f"seed_author_{i:02d}"
        user = db.session.scalar(select(User).where(User.username == uname))
        if user is None:
            user = User(
                username=uname,
                email=f"{uname}@inkwell.local",
                display_name=fake.name(),
                bio=fake.sentence(nb_words=12),
                role="author",
                is_active=True,
            )
            user.set_password(secrets.token_urlsafe(16))
            db.session.add(user)
        author_users.append(user)

    db.session.commit()

    if recorded_creds:
        instance_dir = ROOT / "instance"
        instance_dir.mkdir(parents=True, exist_ok=True)
        creds_path = instance_dir / "demo_accounts.txt"
        with creds_path.open("a", encoding="utf-8") as fh:
            fh.write(f"# Generated {datetime.now(timezone.utc).isoformat()}\n")
            for line in recorded_creds:
                fh.write(line + "\n")

    return author_users


def _commit_with_retry(attempts: int = 3) -> None:
    for idx in range(attempts):
        try:
            db.session.commit()
            return
        except OperationalError:
            db.session.rollback()
            if idx == attempts - 1:
                raise
            time.sleep(1.5 * (idx + 1))


def seed(total_posts: int, total_authors: int, reset: bool, confirm_reset: bool) -> None:
    if reset and not confirm_reset:
        print("Refusing --reset without --confirm-reset flag.", file=sys.stderr)
        sys.exit(2)

    app = create_app()
    fake = Faker()
    Faker.seed(42)

    with app.app_context():
        if reset:
            print("Resetting existing posts, tags, post_tags, and audit_logs...")
            db.session.query(PostTag).delete()
            db.session.query(Post).delete()
            db.session.query(Tag).delete()
            db.session.query(AuditLog).delete()
            db.session.commit()

        existing_published = db.session.scalar(
            select(func.count(Post.id)).where(Post.status == "published")
        ) or 0

        if existing_published >= total_posts:
            print(f"Database already has {existing_published} published posts (target={total_posts}); skipping.")
            return

        to_create = total_posts - existing_published
        tags = _ensure_tags()
        authors = _ensure_demo_accounts(fake, total_authors)

        print(f"Seeding {to_create} posts across {len(authors)} authors in batches of 500...")
        now = datetime.now(timezone.utc)
        batch_size = 500
        created = 0

        while created < to_create:
            current_batch_count = min(batch_size, to_create - created)
            post_batch: list[Post] = []
            tag_selections: list[list[Tag]] = []

            for offset in range(current_batch_count):
                seq = existing_published + created + offset + 1
                topic_tag = tags[seq % len(tags)]
                second_tag = tags[(seq + 3) % len(tags)]
                title_tpl = TITLE_TEMPLATES[seq % len(TITLE_TEMPLATES)]
                title = f"{title_tpl.format(topic=topic_tag.name)} #{seq}"
                slug = f"{slugify(topic_tag.name)}-essay-{seq}-{secrets.token_hex(3)}"

                md_body = (
                    f"## Overview\n\n"
                    f"{fake.paragraph(nb_sentences=4)} In this note we examine **{topic_tag.name}** "
                    f"alongside **{second_tag.name}** under realistic production workloads.\n\n"
                    f"### Implementation Notes\n\n"
                    f"{fake.paragraph(nb_sentences=5)}\n\n"
                    f"```sql\n"
                    f"SELECT id, title, published_at\n"
                    f"FROM posts\n"
                    f"WHERE status = 'published'\n"
                    f"ORDER BY published_at DESC, id DESC\n"
                    f"LIMIT 12;\n"
                    f"```\n\n"
                    f"{fake.paragraph(nb_sentences=4)}\n"
                )
                body_html = render_sanitized_markdown(md_body)
                excerpt = extract_excerpt(md_body)
                rt = calculate_reading_time_min(md_body)
                # Stagger across past 18 months (~540 days)
                delta_seconds = int((seq / max(1, total_posts)) * 540 * 86400)
                published_at = now - timedelta(seconds=delta_seconds)
                author = authors[seq % len(authors)]

                post = Post(
                    author_id=author.id,
                    title=title[:200],
                    subtitle=fake.sentence(nb_words=10)[:300],
                    excerpt=excerpt,
                    slug=slug[:240],
                    body_markdown=md_body,
                    body_html=body_html,
                    status="published",
                    is_featured=(seq == 1),
                    reading_time_minutes=rt,
                    published_at=published_at,
                    created_at=published_at,
                    updated_at=published_at,
                )
                post_batch.append(post)
                chosen = [topic_tag] if topic_tag.id == second_tag.id else [topic_tag, second_tag]
                tag_selections.append(chosen)

            db.session.add_all(post_batch)
            db.session.flush()

            assoc_rows = []
            for post_obj, chosen_tags in zip(post_batch, tag_selections):
                for t in chosen_tags:
                    assoc_rows.append(PostTag(post_id=post_obj.id, tag_id=t.id))
            db.session.add_all(assoc_rows)
            _commit_with_retry()

            created += current_batch_count
            print(f"  Committed {created}/{to_create} posts...")

        cache_service.bump_feed_version()
        print(f"Done. Total published posts now: {existing_published + created}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Inkwell with realistic posts and authors.")
    parser.add_argument("--posts", type=int, default=5000, help="Target published post count")
    parser.add_argument("--authors", type=int, default=20, help="Number of author accounts")
    parser.add_argument("--reset", action="store_true", help="Delete existing posts/tags before seeding")
    parser.add_argument(
        "--confirm-reset",
        action="store_true",
        help="Required confirmation flag when using --reset",
    )
    args = parser.parse_args()
    seed(args.posts, args.authors, args.reset, args.confirm_reset)


if __name__ == "__main__":
    main()
