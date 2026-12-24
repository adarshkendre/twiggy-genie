"""Retain untrusted restaurant copy separately from public catalogue fields."""

import sqlalchemy as sa

from alembic import op

revision = "a81d0c5d74be"
down_revision = "782e6bb5f346"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("restaurants", sa.Column("raw_description", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("restaurants", "raw_description")
