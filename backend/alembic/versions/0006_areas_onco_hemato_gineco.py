"""Add oncologia, hematologia and ginecologia_obstetricia to eixo_a_enum

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06
"""
from __future__ import annotations
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE eixo_a_enum ADD VALUE IF NOT EXISTS 'oncologia'")
        op.execute("ALTER TYPE eixo_a_enum ADD VALUE IF NOT EXISTS 'hematologia'")
        op.execute("ALTER TYPE eixo_a_enum ADD VALUE IF NOT EXISTS 'ginecologia_obstetricia'")


def downgrade() -> None:
    # PostgreSQL does not support removing enum values; nothing to undo.
    pass
