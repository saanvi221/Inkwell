def test_post_crud_slug_dedup_and_reading_time(client, make_user, login_as):
    make_user("user_crud", role="user")
    login_as("user_crud")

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


def test_post_detail_cache_miss_then_hit_for_admin(client, make_user, login_as):
    make_user("cache_admin", role="admin")
    login_as("cache_admin")

    create_resp = client.post(
        "/api/posts",
        json={
            "title": "Caching Deep Dive",
            "body_markdown": "Versioned keys avoid slow Redis SCAN.",
            "status": "published",
        },
    )
    slug = create_resp.get_json()["slug"]

    r_miss = client.get(f"/posts/{slug}")
    assert r_miss.status_code == 200
    assert r_miss.headers.get("X-Cache") == "MISS"

    r_hit = client.get(f"/posts/{slug}")
    assert r_hit.status_code == 200
    assert r_hit.headers.get("X-Cache") == "HIT"


def test_cache_invalidates_immediately_on_edit_and_delete(client, make_user, login_as):
    make_user("inv_admin", role="admin")
    login_as("inv_admin")

    create_resp = client.post(
        "/api/posts",
        json={"title": "Original Cached Title", "body_markdown": "Initial.", "status": "published"},
    )
    data = create_resp.get_json()
    post_id, slug = data["id"], data["slug"]

    assert client.get(f"/posts/{slug}").headers.get("X-Cache") == "MISS"
    assert client.get(f"/posts/{slug}").headers.get("X-Cache") == "HIT"

    assert client.put(f"/api/posts/{post_id}", json={"title": "Updated Fresh Title"}).status_code == 200
    after = client.get(f"/posts/{slug}")
    assert after.headers.get("X-Cache") == "MISS"
    assert b"Updated Fresh Title" in after.data

    assert client.delete(f"/api/posts/{post_id}").status_code == 200
    assert client.get(f"/posts/{slug}").status_code == 404


def test_bookmark_add_list_and_remove_flow(client, make_user, login_as):
    make_user("bm_user", role="user")
    login_as("bm_user")

    create_resp = client.post(
        "/api/posts",
        json={"title": "Bookmarkable Essay", "body_markdown": "Save me.", "status": "published"},
    )
    post_id = create_resp.get_json()["id"]

    add = client.post(f"/api/bookmarks/{post_id}")
    assert add.status_code == 200
    assert add.get_json()["bookmarked"] is True

    listing = client.get("/bookmarks")
    assert listing.status_code == 200
    assert b"Bookmarkable Essay" in listing.data

    rem = client.post(f"/api/bookmarks/{post_id}")
    assert rem.status_code == 200
    assert rem.get_json()["bookmarked"] is False
