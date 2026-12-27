import io

from PIL import Image


def _make_png_bytes(width=80, height=60, color=(184, 74, 39)):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_with_exif():
    img = Image.new("RGB", (100, 80), (40, 90, 120))
    exif = img.getexif()
    exif[271] = "FakeCameraMake"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def test_upload_requires_login(client):
    resp = client.post(
        "/api/media/upload",
        data={"image": (io.BytesIO(_make_png_bytes()), "test.png")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 401


def test_valid_jpeg_strips_exif_and_serves_with_nosniff(client, app, make_user, login_as):
    make_user("photo_user", role="user")
    login_as("photo_user")

    resp = client.post(
        "/api/media/upload",
        data={"image": (io.BytesIO(_make_jpeg_with_exif()), "camera.jpg")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["url"].startswith("/media/")
    assert data["mime_type"] == "image/jpeg"

    served = client.get(data["url"])
    assert served.status_code == 200
    assert served.headers.get("X-Content-Type-Options") == "nosniff"
    assert "immutable" in (served.headers.get("Cache-Control") or "")

    with Image.open(io.BytesIO(served.data)) as clean_img:
        assert len(clean_img.getexif()) == 0


def test_rejects_svg_fake_png_and_oversized_image(client, make_user, login_as):
    make_user("guard_user", role="user")
    login_as("guard_user")

    svg = client.post(
        "/api/media/upload",
        data={"image": (io.BytesIO(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"), "bad.svg")},
        content_type="multipart/form-data",
    )
    assert svg.status_code == 400

    fake_png = client.post(
        "/api/media/upload",
        data={"image": (io.BytesIO(b"MZ-not-a-real-image-executable"), "fake.png")},
        content_type="multipart/form-data",
    )
    assert fake_png.status_code == 400

    big = client.post(
        "/api/media/upload",
        data={"image": (io.BytesIO(b"0" * (5 * 1024 * 1024 + 10)), "huge.png")},
        content_type="multipart/form-data",
    )
    assert big.status_code == 400


def test_media_delete_blocks_other_user_and_allows_admin(client, make_user, login_as):
    make_user("owner_u", role="user")
    make_user("other_u", role="user")
    make_user("mod_admin", role="admin")

    login_as("owner_u")
    up = client.post(
        "/api/media/upload",
        data={"image": (io.BytesIO(_make_png_bytes()), "own.png")},
        content_type="multipart/form-data",
    )
    asset_id = up.get_json()["id"]
    url = up.get_json()["url"]
    client.post("/logout")

    login_as("other_u")
    assert client.delete(f"/api/media/{asset_id}").status_code == 403
    client.post("/logout")

    login_as("mod_admin")
    assert client.delete(f"/api/media/{asset_id}").status_code == 200
    assert client.get(url).status_code == 404


def test_live_links_saved_rendered_safely_and_bad_schemes_rejected(client, make_user, login_as):
    make_user("link_user", role="user")
    login_as("link_user")

    bad = client.post(
        "/api/posts",
        json={
            "title": "Bad Link Essay",
            "body_markdown": "Body.",
            "links": [{"label": "Evil", "url": "javascript:alert(1)"}],
            "status": "draft",
        },
    )
    assert bad.status_code == 400

    bad_data = client.post(
        "/api/posts",
        json={
            "title": "Data Link Essay",
            "body_markdown": "Body.",
            "links": [{"label": "Data", "url": "data:text/html,<script>alert(1)</script>"}],
            "status": "draft",
        },
    )
    assert bad_data.status_code == 400

    good = client.post(
        "/api/posts",
        json={
            "title": "Referenced Essay",
            "body_markdown": "Body with references.",
            "links": [{"label": "PostgreSQL Docs", "url": "https://www.postgresql.org/docs/"}],
            "status": "published",
        },
    )
    assert good.status_code == 201
    slug = good.get_json()["slug"]
    page = client.get(f"/posts/{slug}")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert "postgresql.org" in html
    assert 'rel="noopener noreferrer nofollow ugc"' in html
