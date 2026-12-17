"""Login com Google: status da conta, papel solicitado e aprovação

Idempotente (ADD COLUMN IF NOT EXISTS): o banco de produção pode ter sido criado
por Base.metadata.create_all, sem histórico do Alembic. Nesse caso, rode uma vez:
    alembic stamp 0007 && alembic upgrade head

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-17
"""
from __future__ import annotations
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS google_sub VARCHAR(64)")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(500)")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'pending'")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS requested_role VARCHAR(20)")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS approved_by UUID REFERENCES users(id)")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP WITH TIME ZONE")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub)")

    op.execute("ALTER TABLE users ALTER COLUMN hashed_password DROP NOT NULL")
    op.execute("ALTER TABLE users ALTER COLUMN role DROP NOT NULL")

    # Usuários existentes: ativos continuam ativos, desativados ficam disabled.
    # (Só toca em quem ainda está no default; reexecutar não sobrescreve aprovações.)
    op.execute(
        "UPDATE users SET status = CASE WHEN is_active THEN 'active' ELSE 'disabled' END "
        "WHERE status = 'pending' AND role IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("UPDATE users SET role = 'student' WHERE role IS NULL")
    op.execute("ALTER TABLE users ALTER COLUMN role SET NOT NULL")
    op.execute("DROP INDEX IF EXISTS ix_users_google_sub")
    for col in ("approved_at", "approved_by", "requested_role", "status", "avatar_url", "google_sub"):
        op.execute(f"ALTER TABLE users DROP COLUMN IF EXISTS {col}")
    # hashed_password permanece nullable: contas Google não têm senha para restaurar.
