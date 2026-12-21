"""Gestão de usuários: aprovação de solicitações e administração de contas.

Regra única (auth/roles.py::can_manage): admin gere todos; coordenador gere
professor e aluno; professor gere aluno. Ninguém gere a si mesmo.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import ClassEnrollment, ClassTeacher, EvaluationReport, SimulationSession, TaskAssignment, User
from app.modules.auth import roles
from app.modules.auth.router import require_staff, user_out
from app.modules.auth.schemas import UserOut
from app.modules.auth.service import get_user_by_id

router = APIRouter(prefix="/users", tags=["users"])


class ApproveBody(BaseModel):
    # Papel final; se omitido usa o papel solicitado pelo usuário.
    role: Optional[str] = None


class UpdateBody(BaseModel):
    role: Optional[str] = None
    status: Optional[str] = None  # active | disabled


def _forbidden(detail: str = "Você não pode gerenciar este usuário") -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, detail)


async def _load_target(db: AsyncSession, user_id: uuid.UUID, actor: User) -> User:
    target = await get_user_by_id(db, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuário não encontrado")
    if target.id == actor.id:
        raise _forbidden("Você não pode alterar a própria conta")
    return target


@router.get("/requests", response_model=list[UserOut])
async def list_requests(
    request_status: str = Query(roles.PENDING, alias="status"),
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Solicitações (pendentes por padrão, ou `status=rejected`) cujo papel pedido
    o usuário atual pode aprovar."""
    if request_status not in (roles.PENDING, roles.REJECTED):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Status inválido")
    allowed = roles.manageable_roles(actor.role)
    result = await db.execute(
        select(User)
        .where(User.status == request_status, User.requested_role.in_(allowed), User.id != actor.id)
        .order_by(User.created_at)
    )
    return [user_out(u) for u in result.scalars().all()]


@router.post("/{user_id}/approve", response_model=UserOut)
async def approve(
    user_id: uuid.UUID,
    body: ApproveBody,
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    target = await _load_target(db, user_id, actor)
    if target.status not in (roles.PENDING, roles.REJECTED):
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta conta não está aguardando aprovação")
    # Só decide quem poderia aprovar o papel que foi pedido...
    if not roles.can_manage(actor.role, target.requested_role):
        raise _forbidden()
    # ...e o papel final também precisa estar dentro do que o aprovador pode conceder.
    final_role = body.role or target.requested_role
    if not roles.is_valid_role(final_role):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Papel inválido")
    if not roles.can_manage(actor.role, final_role):
        raise _forbidden("Você não pode conceder este papel")

    target.role = final_role
    target.status = roles.ACTIVE
    target.is_active = True
    target.approved_by = actor.id
    target.approved_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(target)
    return user_out(target)


@router.post("/{user_id}/reject", response_model=UserOut)
async def reject(
    user_id: uuid.UUID,
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    target = await _load_target(db, user_id, actor)
    if target.status != roles.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta conta não está aguardando aprovação")
    if not roles.can_manage(actor.role, target.requested_role):
        raise _forbidden()

    target.status = roles.REJECTED
    target.is_active = False
    target.approved_by = actor.id
    target.approved_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(target)
    return user_out(target)


@router.post("/{user_id}/reopen", response_model=UserOut)
async def reopen(
    user_id: uuid.UUID,
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Devolve uma solicitação recusada para a fila de pendentes."""
    target = await _load_target(db, user_id, actor)
    if target.status != roles.REJECTED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta solicitação não está recusada")
    if not roles.can_manage(actor.role, target.requested_role):
        raise _forbidden()

    target.status = roles.PENDING
    target.approved_by = None
    target.approved_at = None
    await db.commit()
    await db.refresh(target)
    return user_out(target)


@router.get("", response_model=list[UserOut])
async def list_users(
    role: Optional[str] = Query(None),
    user_status: Optional[str] = Query(None, alias="status"),
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Contas com papel definido que o usuário atual pode gerenciar."""
    allowed = roles.manageable_roles(actor.role)
    if role is not None and role not in allowed:
        return []
    stmt = select(User).where(User.role.in_(allowed), User.id != actor.id)
    if role is not None:
        stmt = stmt.where(User.role == role)
    if user_status is not None:
        stmt = stmt.where(User.status == user_status)
    result = await db.execute(stmt.order_by(User.full_name))
    return [user_out(u) for u in result.scalars().all()]


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID,
    body: UpdateBody,
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Muda o papel ou ativa/desativa uma conta já aprovada."""
    target = await _load_target(db, user_id, actor)
    if not roles.can_manage(actor.role, target.role):
        raise _forbidden()

    if body.role is not None:
        if not roles.is_valid_role(body.role):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Papel inválido")
        if not roles.can_manage(actor.role, body.role):
            raise _forbidden("Você não pode conceder este papel")
        target.role = body.role
    if body.status is not None:
        if body.status not in (roles.ACTIVE, roles.DISABLED):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Status inválido")
        target.status = body.status
        target.is_active = body.status == roles.ACTIVE

    await db.commit()
    await db.refresh(target)
    return user_out(target)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: uuid.UUID,
    actor: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Exclui definitivamente a conta e as simulações dela (irreversível)."""
    target = await _load_target(db, user_id, actor)
    # Papel atual, ou o solicitado se a conta ainda não tem papel (pendente/recusada).
    if not roles.can_manage(actor.role, target.role or target.requested_role):
        raise _forbidden()

    sessions = (
        await db.execute(select(SimulationSession).where(SimulationSession.student_id == target.id))
    ).scalars().all()
    for s in sessions:
        # O relatório não tem cascade no banco; mensagens caem junto com a sessão.
        await db.execute(delete(EvaluationReport).where(EvaluationReport.session_id == s.id))
        await db.delete(s)
    await db.execute(delete(TaskAssignment).where(TaskAssignment.student_id == target.id))
    # Matrículas e vínculos de turma (o banco também faz cascade; explícito por segurança).
    await db.execute(delete(ClassEnrollment).where(ClassEnrollment.student_id == target.id))
    await db.execute(delete(ClassTeacher).where(ClassTeacher.teacher_id == target.id))
    # Contas que esta aprovou perdem apenas a referência ao aprovador.
    await db.execute(update(User).where(User.approved_by == target.id).values(approved_by=None))
    await db.delete(target)
    await db.commit()
