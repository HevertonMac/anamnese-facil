"""Regras de tarefas: sorteio de pacientes, acesso do aluno e progresso."""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone
from typing import Optional, Sequence

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AnamneseSubmission, ClassEnrollment, ClassTask, ClassTaskPatient, TaskAssignment, User,
)

OPEN, CLOSED = "open", "closed"
RANDOM, MANUAL = "random", "manual"


def draw_patients(
    student_ids: Sequence[uuid.UUID],
    pool: Sequence[uuid.UUID],
    counts: Optional[dict[uuid.UUID, int]] = None,
    rng: Optional[random.Random] = None,
) -> dict[uuid.UUID, uuid.UUID]:
    """Sorteio balanceado: cada aluno recebe um paciente do conjunto, e a diferença de
    uso entre pacientes nunca passa de 1 (repete só quando há mais alunos que pacientes)."""
    rng = rng or random
    used = {p: (counts or {}).get(p, 0) for p in pool}
    students = list(student_ids)
    rng.shuffle(students)
    result: dict[uuid.UUID, uuid.UUID] = {}
    for sid in students:
        least = min(used.values())
        chosen = rng.choice([p for p in pool if used[p] == least])
        used[chosen] += 1
        result[sid] = chosen
    return result


async def _pool_counts(db: AsyncSession, task_id: uuid.UUID) -> dict[uuid.UUID, int]:
    rows = (
        await db.execute(
            select(TaskAssignment.patient_id, func.count())
            .where(TaskAssignment.task_id == task_id)
            .group_by(TaskAssignment.patient_id)
        )
    ).all()
    return {pid: n for pid, n in rows}


async def assign_new_student(
    db: AsyncSession, student_id: uuid.UUID, class_id: uuid.UUID, created_ids: Optional[list[uuid.UUID]] = None
) -> int:
    """Aluno aprovado na turma recebe as tarefas aleatórias abertas que já existiam.
    Não faz commit; devolve quantas atribuições criou (e, se `created_ids` vier, acrescenta os ids a ela)."""
    tasks = (
        await db.execute(
            select(ClassTask).where(
                ClassTask.class_id == class_id, ClassTask.mode == RANDOM, ClassTask.status == OPEN
            )
        )
    ).scalars().all()
    created = 0
    for task in tasks:
        already = (
            await db.execute(
                select(TaskAssignment.id).where(
                    TaskAssignment.task_id == task.id, TaskAssignment.student_id == student_id
                )
            )
        ).first()
        if already is not None:
            continue
        pool = list((await db.execute(
            select(ClassTaskPatient.patient_id).where(ClassTaskPatient.task_id == task.id)
        )).scalars().all())
        if not pool:
            continue
        counts = await _pool_counts(db, task.id)
        patient_id = draw_patients([student_id], pool, counts)[student_id]
        new_id = uuid.uuid4()
        db.add(TaskAssignment(id=new_id, task_id=task.id, student_id=student_id, patient_id=patient_id))
        if created_ids is not None:
            created_ids.append(new_id)
        created += 1
    return created


async def approved_student_ids(db: AsyncSession, class_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await db.execute(
        select(ClassEnrollment.student_id).where(
            ClassEnrollment.class_id == class_id, ClassEnrollment.status == "approved"
        )
    )
    return list(rows.scalars().all())


def is_overdue(task: ClassTask) -> bool:
    return task.due_at is not None and task.due_at < datetime.now(timezone.utc)


def progress_state(total_sessions: int, ended_sessions: int, submitted: bool = False) -> str:
    """Situação do aluno na tarefa. "Concluída" (done) = anamnese submetida.

    pending       nem conversou
    in_progress   conversou, ainda sem encerrar
    to_submit     encerrou a conversa e falta submeter a anamnese (inclui tarefas antigas, de
                  antes da submissão existir)
    done          anamnese submetida
    """
    if submitted:
        return "done"
    if ended_sessions > 0:
        return "to_submit"
    return "in_progress" if total_sessions > 0 else "pending"


async def submitted_assignment_ids(db: AsyncSession, assignment_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Atribuições com anamnese submetida (rascunho não conta)."""
    if not assignment_ids:
        return set()
    rows = await db.execute(
        select(AnamneseSubmission.assignment_id).where(
            AnamneseSubmission.assignment_id.in_(assignment_ids), AnamneseSubmission.submitted_at.is_not(None)
        )
    )
    return set(rows.scalars().all())


async def is_patient_assigned(db: AsyncSession, user: User, patient_id: uuid.UUID) -> bool:
    row = await db.execute(
        select(TaskAssignment.id)
        .where(TaskAssignment.student_id == user.id, TaskAssignment.patient_id == patient_id)
        .limit(1)
    )
    return row.first() is not None


async def assignment_for_chat(db: AsyncSession, user: User, assignment_id: Optional[uuid.UUID]) -> TaskAssignment:
    """Valida que o aluno pode iniciar uma conversa por esta atribuição."""
    if assignment_id is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Você só pode conversar com pacientes atribuídos por uma tarefa"
        )
    assignment = await db.get(TaskAssignment, assignment_id)
    if assignment is None or assignment.student_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tarefa não encontrada")
    task = await db.get(ClassTask, assignment.task_id)
    if task is None or task.status != OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta tarefa está encerrada")
    if is_overdue(task):
        raise HTTPException(status.HTTP_409_CONFLICT, "O prazo desta tarefa terminou")
    return assignment
