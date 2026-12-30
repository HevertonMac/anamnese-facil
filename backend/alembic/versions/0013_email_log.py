"""Tabela email_log (reservada para as notificações por e-mail, ainda não implementadas)

Já aplicada em produção; mantida para o histórico do Alembic ficar consistente.

Idempotente (IF NOT EXISTS).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-30
"""
from __future__ import annotations
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS email_log (
            id UUID PRIMARY KEY,
            kind VARCHAR(30) NOT NULL,
            assignment_id UUID NOT NULL REFERENCES task_assignments(id) ON DELETE CASCADE,
            recipient VARCHAR(255) NOT NULL,
            status VARCHAR(10) NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
            sent_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT uq_email_log_kind_assignment UNIQUE (kind, assignment_id)
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_email_log_assignment_id ON email_log (assignment_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS email_log")
