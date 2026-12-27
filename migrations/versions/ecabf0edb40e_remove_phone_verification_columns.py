"""remove phone verification columns

Revision ID: ecabf0edb40e
Revises: ea5f129e872f
Create Date: 2026-12-27 17:22:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "ecabf0edb40e"
down_revision = "ea5f129e872f"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("pending_registrations", schema=None) as batch_op:
        batch_op.drop_index("ix_pending_registrations_phone_e164")
        batch_op.drop_column("phone_verified_at")
        batch_op.drop_column("phone_last_sent_at")
        batch_op.drop_column("phone_otp_attempts")
        batch_op.drop_column("phone_otp_expires_at")
        batch_op.drop_column("phone_otp_hash")
        batch_op.drop_column("phone_e164")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index("ix_users_phone_e164")
        batch_op.drop_column("phone_verified_at")
        batch_op.drop_column("phone_e164")


def downgrade():
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("phone_e164", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index("ix_users_phone_e164", ["phone_e164"], unique=True)

    with op.batch_alter_table("pending_registrations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("phone_e164", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("phone_otp_hash", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("phone_otp_expires_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column("phone_otp_attempts", sa.Integer(), server_default="0", nullable=False)
        )
        batch_op.add_column(sa.Column("phone_last_sent_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index("ix_pending_registrations_phone_e164", ["phone_e164"], unique=False)
