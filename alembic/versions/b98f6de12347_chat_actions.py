"""Pending profile changes, favourites and short-lived group invites."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "b98f6de12347"
down_revision = "f25e6322bec2"


def upgrade():
    op.add_column("carts", sa.Column("pending_profile", JSONB()))
    op.add_column("carts", sa.Column("invite_hash", sa.String()))
    op.add_column("carts", sa.Column("invite_until", sa.DateTime(timezone=True)))
    op.create_unique_constraint("uq_cart_invite", "carts", ["invite_hash"])
    op.create_table(
        "favourites",
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("dish_id", sa.String(), sa.ForeignKey("dishes.id"), primary_key=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("favourites")
    op.drop_constraint("uq_cart_invite", "carts", type_="unique")
    for name in ("invite_until", "invite_hash", "pending_profile"):
        op.drop_column("carts", name)
