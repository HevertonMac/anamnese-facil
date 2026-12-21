"""Tarefas de turma: atribuição de pacientes a alunos

Idempotente (IF NOT EXISTS). Rode ANTES do deploy do código: o modelo passa a ler
simulation_sessions.assignment_id, e o create_all não adiciona colunas a tabelas existentes.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-21
"""
from __future__ import annotations
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS class_tasks (
            id UUID PRIMARY KEY,
            class_id UUID NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            title VARCHAR(160) NOT NULL,
            instructions TEXT,
            due_at TIMESTAMP WITH TIME ZONE,
            mode VARCHAR(10) NOT NULL,
            status VARCHAR(10) NOT NULL DEFAULT 'open',
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_class_tasks_class_id ON class_tasks (class_id)")
    op.execute("""
        CREATE TABLE IF NOT EXISTS class_task_patients (
            task_id UUID NOT NULL REFERENCES class_tasks(id) ON DELETE CASCADE,
            patient_id UUID NOT NULL REFERENCES virtual_patients(id) ON DELETE CASCADE,
            PRIMARY KEY (task_id, patient_id)
        )""")
    op.execute("""
        CREATE TABLE IF NOT EXISTS task_assignments (
            id UUID PRIMARY KEY,
            task_id UUID NOT NULL REFERENCES class_tasks(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            patient_id UUID NOT NULL REFERENCES virtual_patients(id) ON DELETE CASCADE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
            CONSTRAINT uq_assignment_task_student UNIQUE (task_id, student_id)
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_task_assignments_task_id ON task_assignments (task_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_task_assignments_student_id ON task_assignments (student_id)")
    op.execute(
        "ALTER TABLE simulation_sessions ADD COLUMN IF NOT EXISTS assignment_id UUID "
        "REFERENCES task_assignments(id) ON DELETE SET NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_simulation_sessions_assignment_id ON simulation_sessions (assignment_id)")


def downgrade() -> None:
    op.execute("ALTER TABLE simulation_sessions DROP COLUMN IF EXISTS assignment_id")
    op.execute("DROP TABLE IF EXISTS task_assignments")
    op.execute("DROP TABLE IF EXISTS class_task_patients")
    op.execute("DROP TABLE IF EXISTS class_tasks")
