"""unify user role add media links bookmarks otp

Revision ID: fd60edc296f1
Revises: 8cb200146f9f
Create Date: 2026-12-27 16:08:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "fd60edc296f1"
down_revision = "8cb200146f9f"
branch_labels = None
depends_on = None


def _canonicalize_existing_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.split("+", 1)[0].replace(".", "")
        return f"{local}@gmail.com"
    return email


def upgrade():
    conn = op.get_bind()

    # 1. Update users table columns & default role
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("email_canonical", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("phone_e164", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.alter_column(
            "role",
            existing_type=sa.String(length=20),
            nullable=False,
            server_default="user",
        )
        batch_op.create_index("ix_users_email_canonical", ["email_canonical"], unique=True)
        batch_op.create_index("ix_users_phone_e164", ["phone_e164"], unique=True)

    # 2. Unify reader + author -> user (leaving admin untouched)
    conn.execute(sa.text("UPDATE users SET role = 'user' WHERE role IN ('reader', 'author')"))

    # 3. Backfill email_canonical safely without colliding on duplicates
    seen: set[str] = set()
    rows = conn.execute(sa.text("SELECT id, email FROM users ORDER BY id ASC")).fetchall()
    for user_id, email in rows:
        canon = _canonicalize_existing_email(email)
        if canon in seen:
            canon = email.strip().lower()
        seen.add(canon)
        conn.execute(
            sa.text("UPDATE users SET email_canonical = :canon WHERE id = :uid"),
            {"canon": canon, "uid": user_id},
        )

    # 4. Add cover_alt to posts
    with op.batch_alter_table("posts", schema=None) as batch_op:
        batch_op.add_column(sa.Column("cover_alt", sa.String(length=240), nullable=True))

    # 5. Create post_links table
    op.create_table(
        "post_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("post_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("domain", sa.String(length=120), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_post_links_post_id", "post_links", ["post_id"], unique=False)

    # 6. Create media_assets table
    op.create_table(
        "media_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("storage_backend", sa.String(length=20), nullable=False),
        sa.Column("filename_or_key", sa.String(length=255), nullable=False),
        sa.Column("public_url", sa.String(length=500), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("filename_or_key"),
    )
    op.create_index("ix_media_assets_owner_id", "media_assets", ["owner_id"], unique=False)

    # 7. Create bookmarks table
    op.create_table(
        "bookmarks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("post_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "post_id", name="uq_bookmarks_user_post"),
    )
    op.create_index("ix_bookmarks_user_id", "bookmarks", ["user_id"], unique=False)
    op.create_index("ix_bookmarks_post_id", "bookmarks", ["post_id"], unique=False)


def downgrade():
    op.drop_index("ix_bookmarks_post_id", table_name="bookmarks")
    op.drop_index("ix_bookmarks_user_id", table_name="bookmarks")
    op.drop_table("bookmarks")

    op.drop_index("ix_media_assets_owner_id", table_name="media_assets")
    op.drop_table("media_assets")

    op.drop_index("ix_post_links_post_id", table_name="post_links")
    op.drop_table("post_links")

    with op.batch_alter_table("posts", schema=None) as batch_op:
        batch_op.drop_column("cover_alt")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index("ix_users_phone_e164")
        batch_op.drop_index("ix_users_email_canonical")
        batch_op.alter_column(
            "role",
            existing_type=sa.String(length=20),
            nullable=False,
            server_default="reader",
        )
        batch_op.drop_column("phone_verified_at")
        batch_op.drop_column("phone_e164")
        batch_op.drop_column("email_verified_at")
        batch_op.drop_column("email_canonical")
