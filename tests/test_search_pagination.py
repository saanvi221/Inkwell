from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import Post, Tag


def _seed_posts(app, author, count=6):
    base_ts = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
    with app.app_context():
        tag_pg = Tag(name="PostgreSQL", slug="postgresql")
        tag_redis = Tag(name="Redis", slug="redis")
        db.session.add_all([tag_pg, tag_redis])
        db.session.flush()

        for i in range(count):
            post = Post(
                author_id=author.id,
                title=f"Systems Essay {i}",
                slug=f"systems-essay-{i}",
                excerpt=f"Deep dive into keyset pagination and {'postgresql' if i % 2 == 0 else 'redis'} #{i}.",
                body_markdown=f"Content about {'postgresql' if i % 2 == 0 else 'redis'} indexing.",
                body_html=f"<p>Content about {'postgresql' if i % 2 == 0 else 'redis'} indexing.</p>",
                status="published",
                reading_time_minutes=2,
                published_at=base_ts - timedelta(minutes=i),
            )
            post.tags = [tag_pg if i % 2 == 0 else tag_redis]
            db.session.add(post)
        db.session.commit()


def test_keyset_pagination_returns_disjoint_pages(client, app, make_user):
    author = make_user("pag_author", role="author")
    _seed_posts(app, author, count=5)

    p1 = client.get("/api/posts?limit=2").get_json()
    assert len(p1["items"]) == 2
    assert p1["has_more"] is True
    assert p1["next_cursor"]

    p2 = client.get(f"/api/posts?limit=2&cursor={p1['next_cursor']}").get_json()
    assert len(p2["items"]) == 2
    assert p2["has_more"] is True

    p3 = client.get(f"/api/posts?limit=2&cursor={p2['next_cursor']}").get_json()
    assert len(p3["items"]) == 1
    assert p3["has_more"] is False
    assert p3["next_cursor"] is None

    ids = [x["id"] for page in (p1, p2, p3) for x in page["items"]]
    assert len(ids) == len(set(ids)) == 5


def test_invalid_cursor_returns_400(client):
    resp = client.get("/api/posts?cursor=not-a-valid-cursor!!!")
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_tag_filter_scopes_results(client, app, make_user):
    author = make_user("tag_author", role="author")
    _seed_posts(app, author, count=6)

    resp = client.get("/api/posts?tag=postgresql&limit=10")
    assert resp.status_code == 200
    items = resp.get_json()["items"]
    assert len(items) == 3
    for item in items:
        assert any(t["slug"] == "postgresql" for t in item["tags"])


def test_search_returns_safe_mark_snippets(client, app, make_user):
    author = make_user("search_author", role="author")
    _seed_posts(app, author, count=4)

    resp = client.get("/api/posts?q=keyset")
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["items"]) == 4
    snippet = data["items"][0]["snippet"]
    assert "<mark>" in snippet
    assert "<script" not in snippet.lower()
