"""Add acompanhante state (label, presente) to simulation_sessions

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06
"""
from __future__ import annotations
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("simulation_sessions", sa.Column("acompanhante_label", sa.String(120), nullable=True))
    op.add_column("simulation_sessions", sa.Column("acompanhante_presente", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("simulation_sessions", "acompanhante_presente")
    op.drop_column("simulation_sessions", "acompanhante_label")
