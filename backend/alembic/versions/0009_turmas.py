"""Turmas, professores da turma e matrículas

Idempotente (IF NOT EXISTS): o banco pode ter sido criado por Base.metadata.create_all.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-21
"""
from __future__ import annotations
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS classes (
            id UUID PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            period VARCHAR(30),
            status VARCHAR(10) NOT NULL DEFAULT 'open',
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        )""")
    # Bancos onde o create_all rodou com uma versão anterior do modelo (com `discipline`).
    op.execute("ALTER TABLE classes DROP COLUMN IF EXISTS discipline")
    op.execute("ALTER TABLE classes ALTER COLUMN name TYPE VARCHAR(160)")
    op.execute("""
        CREATE TABLE IF NOT EXISTS class_teachers (
            class_id UUID NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (class_id, teacher_id)
        )""")
    op.execute("""
        CREATE TABLE IF NOT EXISTS class_enrollments (
            id UUID PRIMARY KEY,
            class_id UUID NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status VARCHAR(10) NOT NULL DEFAULT 'pending',
            decided_by UUID REFERENCES users(id) ON DELETE SET NULL,
            decided_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
            CONSTRAINT uq_enrollment_class_student UNIQUE (class_id, student_id)
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS class_enrollments")
    op.execute("DROP TABLE IF EXISTS class_teachers")
    op.execute("DROP TABLE IF EXISTS classes")
