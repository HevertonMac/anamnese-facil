"""Regras de turma compartilhadas (acesso do aluno e permissão de gestão)."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ClassEnrollment, ClassTeacher, User

PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
OPEN, CLOSED = "open", "closed"


async def has_approved_enrollment(db: AsyncSession, user: User) -> bool:
    """Aluno só usa a plataforma com ao menos uma matrícula aprovada."""
    row = await db.execute(
        select(ClassEnrollment.id)
        .where(ClassEnrollment.student_id == user.id, ClassEnrollment.status == APPROVED)
        .limit(1)
    )
    return row.first() is not None


async def can_manage_class(db: AsyncSession, user: User, class_id: uuid.UUID) -> bool:
    """Admin e coordenador gerem qualquer turma; professor só as suas."""
    if user.role in ("admin", "coordinator"):
        return True
    if user.role != "teacher":
        return False
    row = await db.execute(
        select(ClassTeacher.class_id).where(ClassTeacher.class_id == class_id, ClassTeacher.teacher_id == user.id)
    )
    return row.first() is not None
