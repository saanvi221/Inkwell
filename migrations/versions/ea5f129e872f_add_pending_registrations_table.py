"""add pending_registrations table

Revision ID: ea5f129e872f
Revises: fd60edc296f1
Create Date: 2026-12-27 17:06:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "ea5f129e872f"
down_revision = "fd60edc296f1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pending_registrations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(length=96), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("email_canonical", sa.String(length=255), nullable=False),
        sa.Column("phone_e164", sa.String(length=20), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("email_otp_hash", sa.String(length=128), nullable=True),
        sa.Column("email_otp_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_otp_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("email_last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("phone_otp_hash", sa.String(length=128), nullable=True),
        sa.Column("phone_otp_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("phone_otp_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("phone_last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token"),
    )
    op.create_index("ix_pending_registrations_token", "pending_registrations", ["token"], unique=True)
    op.create_index("ix_pending_registrations_username", "pending_registrations", ["username"], unique=False)
    op.create_index("ix_pending_registrations_email_canonical", "pending_registrations", ["email_canonical"], unique=False)
    op.create_index("ix_pending_registrations_phone_e164", "pending_registrations", ["phone_e164"], unique=False)
    op.create_index("ix_pending_registrations_expires_at", "pending_registrations", ["expires_at"], unique=False)


def downgrade():
    op.drop_index("ix_pending_registrations_expires_at", table_name="pending_registrations")
    op.drop_index("ix_pending_registrations_phone_e164", table_name="pending_registrations")
    op.drop_index("ix_pending_registrations_email_canonical", table_name="pending_registrations")
    op.drop_index("ix_pending_registrations_username", table_name="pending_registrations")
    op.drop_index("ix_pending_registrations_token", table_name="pending_registrations")
    op.drop_table("pending_registrations")
