"""Notificações por e-mail ao aluno: tarefa recebida e prazo em 24 h sem submissão.

Regras:
 - Envio fora do pedido (BackgroundTasks): falha de e-mail nunca atrapalha criar a tarefa.
 - `email_log` tem unicidade (tipo, atribuição): a linha é reservada ANTES de enviar, então duas
   execuções simultâneas não mandam o mesmo e-mail duas vezes.
 - Sem chave configurada, só vai para o log (e nada é reservado).
 - O texto não traz dados do caso clínico.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AnamneseSubmission, ClassTask, EmailLog, SchoolClass, TaskAssignment, User,
)
from app.modules.auth import roles
from app.modules.notifications import email

log = logging.getLogger(__name__)

TASK_ASSIGNED = "task_assigned"
DEADLINE_REMINDER = "deadline_reminder"
REMINDER_WINDOW = timedelta(hours=24)
MAX_ATTEMPTS = 3
REMINDER_BATCH = 200


def app_url() -> str:
    return os.environ.get("APP_BASE_URL", "").rstrip("/")


def _link(path: str) -> str:
    base = app_url()
    return f"\n\nAcesse: {base}{path}" if base else ""


def _fmt(dt: datetime) -> str:
    # horário de Brasília (UTC-3, sem horário de verão desde 2019)
    return (dt - timedelta(hours=3)).strftime("%d/%m/%Y às %H:%M")


def build_message(kind: str, user: User, task: ClassTask, school_class: SchoolClass, assignment_id: uuid.UUID) -> email.Message:
    turma = f"{school_class.period} - {school_class.name}" if school_class.period else school_class.name
    nome = (user.full_name or "").split(" ")[0] or "Olá"
    if kind == TASK_ASSIGNED:
        prazo = f"Prazo: {_fmt(task.due_at)}." if task.due_at else "Esta tarefa não tem prazo definido."
        return email.Message(
            to=user.email,
            subject=f"Nova tarefa: {task.title}",
            text=(f"Olá, {nome}!\n\nVocê recebeu uma nova tarefa na turma {turma}: {task.title}.\n{prazo}"
                  f"\n\nConverse com o paciente virtual e depois redija a anamnese na plataforma Ausculta."
                  f"{_link(f'/tarefas/{assignment_id}')}"),
        )
    return email.Message(
        to=user.email,
        subject=f"Prazo em menos de 24 h: {task.title}",
        text=(f"Olá, {nome}!\n\nA tarefa \"{task.title}\" (turma {turma}) vence em {_fmt(task.due_at)} e a sua "
              f"anamnese ainda não foi submetida.{_link(f'/tarefas/{assignment_id}')}"),
    )


async def _claim(db: AsyncSession, kind: str, assignment_id: uuid.UUID, recipient: str) -> EmailLog | None:
    """Reserva o envio. None = já existe registro (enviado, em andamento ou esgotado)."""
    existing = (await db.execute(
        select(EmailLog).where(EmailLog.kind == kind, EmailLog.assignment_id == assignment_id)
    )).scalar_one_or_none()
    if existing is not None:
        # só retenta o que falhou, e um número limitado de vezes
        if existing.status == "failed" and existing.attempts < MAX_ATTEMPTS:
            existing.status = "pending"
            await db.commit()
            return existing
        return None
    row = EmailLog(id=uuid.uuid4(), kind=kind, assignment_id=assignment_id, recipient=recipient, status="pending", attempts=0)
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:  # outra execução reservou primeiro
        await db.rollback()
        return None
    return row


async def _deliver(db: AsyncSession, kind: str, user: User, task: ClassTask, school_class: SchoolClass,
                   assignment_id: uuid.UUID) -> bool:
    row = await _claim(db, kind, assignment_id, user.email)
    if row is None:
        return False
    row.attempts += 1
    try:
        await email.send(build_message(kind, user, task, school_class, assignment_id))
        row.status, row.error, row.sent_at = "sent", None, datetime.now(timezone.utc)
    except Exception as exc:  # qualquer falha vira registro, nunca exceção para quem chamou
        row.status, row.error = "failed", str(exc)[:500]
        log.warning("[email] falha ao enviar %s para %s: %s", kind, user.email, exc)
    await db.commit()
    return row.status == "sent"


async def _load(db: AsyncSession, assignment_ids: Iterable[uuid.UUID]):
    return (await db.execute(
        select(TaskAssignment.id, User, ClassTask, SchoolClass)
        .join(User, User.id == TaskAssignment.student_id)
        .join(ClassTask, ClassTask.id == TaskAssignment.task_id)
        .join(SchoolClass, SchoolClass.id == ClassTask.class_id)
        .where(TaskAssignment.id.in_(list(assignment_ids)))
    )).all()


async def notify_task_assigned(assignment_ids: list[uuid.UUID]) -> None:
    """Avisa os alunos das atribuições novas. Roda em segundo plano, com sessão própria."""
    if not assignment_ids:
        return
    if not email.is_configured():
        log.info("[email] %d aviso(s) de tarefa não enviados: RESEND_API_KEY não configurada", len(assignment_ids))
        return
    try:
        from app.db.database import async_session_factory

        async with async_session_factory() as db:
            for aid, user, task, school_class in await _load(db, assignment_ids):
                if user.status != roles.ACTIVE:
                    continue
                await _deliver(db, TASK_ASSIGNED, user, task, school_class, aid)
    except Exception:
        log.exception("[email] erro ao notificar tarefa atribuída")


async def send_deadline_reminders(db: AsyncSession, now: datetime | None = None) -> dict:
    """Lembra quem tem prazo nas próximas 24 h e ainda não submeteu. Idempotente (email_log).
    Chamado por um agendador externo (POST /internal/reminders)."""
    now = now or datetime.now(timezone.utc)
    result = {"candidates": 0, "sent": 0, "skipped": 0, "configured": email.is_configured()}
    rows = (await db.execute(
        select(TaskAssignment.id, User, ClassTask, SchoolClass)
        .join(User, User.id == TaskAssignment.student_id)
        .join(ClassTask, ClassTask.id == TaskAssignment.task_id)
        .join(SchoolClass, SchoolClass.id == ClassTask.class_id)
        .outerjoin(AnamneseSubmission, AnamneseSubmission.assignment_id == TaskAssignment.id)
        .where(
            ClassTask.status == "open",
            ClassTask.due_at.is_not(None),
            ClassTask.due_at > now,
            ClassTask.due_at <= now + REMINDER_WINDOW,
            AnamneseSubmission.submitted_at.is_(None),
            User.status == roles.ACTIVE,
        )
        .limit(REMINDER_BATCH)
    )).all()
    result["candidates"] = len(rows)
    if not email.is_configured():
        log.info("[email] %d lembrete(s) de prazo não enviados: RESEND_API_KEY não configurada", len(rows))
        return result
    for aid, user, task, school_class in rows:
        if await _deliver(db, DEADLINE_REMINDER, user, task, school_class, aid):
            result["sent"] += 1
        else:
            result["skipped"] += 1
    return result
