"""Anamnese redigida pelo aluno (rascunho + submissão por atribuição)

Idempotente (IF NOT EXISTS). Tarefas antigas não são alteradas: as que já têm conversa
encerrada passam a aparecer como "falta submeter" até o aluno redigir a anamnese.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-30
"""
from __future__ import annotations
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS anamnese_submissions (
            id UUID PRIMARY KEY,
            assignment_id UUID NOT NULL UNIQUE REFERENCES task_assignments(id) ON DELETE CASCADE,
            draft JSONB NOT NULL DEFAULT '{}'::jsonb,
            content JSONB,
            submitted_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS anamnese_submissions")
