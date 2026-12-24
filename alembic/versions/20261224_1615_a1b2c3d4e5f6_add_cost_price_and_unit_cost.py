"""Add cost_price to products/product_variants and unit_cost to order_items.

Revision ID: a1b2c3d4e5f6
Revises: d305b163bde8
Create Date: 2026-12-24 16:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "d305b163bde8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("products", sa.Column("cost_price", sa.Integer(), nullable=True))
    op.add_column("product_variants", sa.Column("cost_price", sa.Integer(), nullable=True))
    op.add_column("order_items", sa.Column("unit_cost", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("order_items", "unit_cost")
    op.drop_column("product_variants", "cost_price")
    op.drop_column("products", "cost_price")
