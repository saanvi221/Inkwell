"""add postgres gin fts index

Revision ID: 8cb200146f9f
Revises: e06c99214aed
Create Date: 2026-12-25 14:00:04.725320

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '8cb200146f9f'
down_revision = 'e06c99214aed'
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_posts_fts_gin
            ON posts
            USING gin (
                to_tsvector(
                    'english',
                    coalesce(title, '') || ' ' || coalesce(excerpt, '') || ' ' || coalesce(body_html, '')
                )
            );
            """
        )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_posts_fts_gin;")
