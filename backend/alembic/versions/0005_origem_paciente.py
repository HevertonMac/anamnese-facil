"""Add origem (gerado | manual | importado) to virtual_patients

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05
"""
from __future__ import annotations
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "virtual_patients",
        sa.Column("origem", sa.String(20), nullable=False, server_default="manual"),
    )
    # Backfill: gerados por IA, depois importados por script (arquivo de origem); o resto fica "manual".
    op.execute("UPDATE virtual_patients SET origem = 'gerado' WHERE case_data->>'gerado_por_llm' = 'true'")
    op.execute(
        "UPDATE virtual_patients SET origem = 'importado' "
        "WHERE origem = 'manual' AND case_data->>'arquivo_origem' IS NOT NULL"
    )
    op.create_index("ix_virtual_patients_origem", "virtual_patients", ["origem"])


def downgrade() -> None:
    op.drop_index("ix_virtual_patients_origem", table_name="virtual_patients")
    op.drop_column("virtual_patients", "origem")
