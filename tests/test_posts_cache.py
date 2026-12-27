def test_post_crud_slug_dedup_and_reading_time(client, make_user, login_as):
    make_user("author_crud", role="author")
    login_as("author_crud")

    long_body = " ".join(["engineering"] * 450)
    r1 = client.post(
        "/api/posts",
        json={"title": "Duplicate Slug Title", "body_markdown": long_body, "status": "published"},
    )
    assert r1.status_code == 201
    p1 = r1.get_json()
    assert p1["reading_time_minutes"] == 3

    r2 = client.post(
        "/api/posts",
        json={"title": "Duplicate Slug Title", "body_markdown": "Short post.", "status": "draft"},
    )
    assert r2.status_code == 201
    p2 = r2.get_json()
    assert p1["slug"] != p2["slug"]

    del_resp = client.delete(f"/api/posts/{p2['id']}")
    assert del_resp.status_code == 200
    assert del_resp.get_json()["deleted"] is True


def test_post_detail_cache_miss_then_hit(client, make_user, login_as):
    make_user("cache_author", role="author")
    login_as("cache_author")

    create_resp = client.post(
        "/api/posts",
        json={
            "title": "Caching Deep Dive",
            "body_markdown": "Versioned keys avoid slow Redis SCAN.",
            "status": "published",
        },
    )
    slug = create_resp.get_json()["slug"]
    client.post("/logout")

    r_miss = client.get(f"/posts/{slug}")
    assert r_miss.status_code == 200
    assert r_miss.headers.get("X-Cache") == "MISS"

    r_hit = client.get(f"/posts/{slug}")
    assert r_hit.status_code == 200
    assert r_hit.headers.get("X-Cache") == "HIT"


def test_cache_invalidates_immediately_on_edit(client, make_user, login_as):
    make_user("inv_author", role="author")
    login_as("inv_author")

    create_resp = client.post(
        "/api/posts",
        json={
            "title": "Original Cached Title",
            "body_markdown": "Initial body text.",
            "status": "published",
        },
    )
    data = create_resp.get_json()
    post_id, slug = data["id"], data["slug"]

    assert client.get(f"/posts/{slug}").headers.get("X-Cache") == "MISS"
    assert client.get(f"/posts/{slug}").headers.get("X-Cache") == "HIT"

    upd = client.put(f"/api/posts/{post_id}", json={"title": "Updated Fresh Title"})
    assert upd.status_code == 200

    after = client.get(f"/posts/{slug}")
    assert after.status_code == 200
    assert after.headers.get("X-Cache") == "MISS"
    assert b"Updated Fresh Title" in after.data


def test_cache_invalidates_immediately_on_delete(client, make_user, login_as):
    make_user("del_author", role="author")
    login_as("del_author")

    create_resp = client.post(
        "/api/posts",
        json={"title": "Soon Deleted Post", "body_markdown": "Goodbye.", "status": "published"},
    )
    data = create_resp.get_json()
    post_id, slug = data["id"], data["slug"]

    assert client.get(f"/posts/{slug}").headers.get("X-Cache") == "MISS"
    assert client.get(f"/posts/{slug}").headers.get("X-Cache") == "HIT"

    assert client.delete(f"/api/posts/{post_id}").status_code == 200
    assert client.get(f"/posts/{slug}").status_code == 404
