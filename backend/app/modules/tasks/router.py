"""Tarefas de turma: a equipe atribui pacientes aos alunos; o aluno só conversa com eles por aqui.

Dois modos:
  random  sorteia, entre um conjunto de pacientes escolhidos, um paciente para cada aluno da
          turma (balanceado); quem for aprovado depois também recebe.
  manual  o professor escolhe o paciente de cada aluno (um aluno, vários ou todos).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import (
    AnamneseSubmission, ClassTask, ClassTaskPatient, SchoolClass, SimulationSession, TaskAssignment, User, VirtualPatient,
)
from app.modules.auth.router import get_current_user, require_staff
from app.modules.classes import service as class_service
from app.modules.notifications.service import notify_task_assigned
from app.modules.tasks import service
from app.modules.tasks.service import CLOSED, MANUAL, OPEN, RANDOM

router = APIRouter(tags=["tasks"])


class AssignmentIn(BaseModel):
    student_id: uuid.UUID
    patient_id: uuid.UUID


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    instructions: Optional[str] = Field(None, max_length=4000)
    due_at: Optional[datetime] = None
    mode: Literal["random", "manual"]
    patient_ids: list[uuid.UUID] = []          # conjunto do sorteio (mode=random)
    assignments: list[AssignmentIn] = []       # aluno -> paciente (mode=manual)


class TaskUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=160)
    instructions: Optional[str] = Field(None, max_length=4000)
    due_at: Optional[datetime] = None  # enviar null remove o prazo
    status: Optional[str] = None       # open | closed


class PatientBrief(BaseModel):
    id: str
    case_number: int
    nome: str
    idade: int
    queixa_principal: str


class AssignmentOut(BaseModel):
    id: str
    student_id: str
    student_name: str
    patient: PatientBrief
    sessions: int = 0
    state: str = "pending"  # pending | in_progress | to_submit | done (done = anamnese submetida)
    submitted_at: Optional[datetime] = None


class TaskOut(BaseModel):
    id: str
    class_id: str
    title: str
    instructions: Optional[str] = None
    due_at: Optional[datetime] = None
    mode: str
    status: str
    overdue: bool = False
    pool: list[PatientBrief] = []
    assignments: list[AssignmentOut] = []
    done_count: int = 0


class MyAssignmentOut(BaseModel):
    id: str  # id da atribuição: é o que o chat recebe para iniciar a conversa
    task_id: str
    task_title: str
    instructions: Optional[str] = None
    due_at: Optional[datetime] = None
    class_title: str
    state: str
    overdue: bool
    can_start: bool
    patient: PatientBrief
    last_session_id: Optional[str] = None
    submitted_at: Optional[datetime] = None
    can_write: bool = False  # pode editar/enviar a anamnese (tarefa aberta e dentro do prazo)
    has_interview: bool = False


def _brief(p: VirtualPatient) -> PatientBrief:
    return PatientBrief(
        id=str(p.id), case_number=p.case_number, nome=p.nome, idade=p.idade, queixa_principal=p.queixa_principal
    )


def _forbidden() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, "Você não pode gerenciar as tarefas desta turma")


async def _class_or_404(db: AsyncSession, class_id: uuid.UUID) -> SchoolClass:
    school_class = await db.get(SchoolClass, class_id)
    if school_class is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Turma não encontrada")
    return school_class


async def _task_or_404(db: AsyncSession, task_id: uuid.UUID) -> ClassTask:
    task = await db.get(ClassTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tarefa não encontrada")
    return task


async def _session_stats(db: AsyncSession, assignment_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
    """assignment_id -> (sessões, sessões encerradas)."""
    if not assignment_ids:
        return {}
    rows = (
        await db.execute(
            select(SimulationSession.assignment_id, SimulationSession.status, func.count())
            .where(SimulationSession.assignment_id.in_(assignment_ids))
            .group_by(SimulationSession.assignment_id, SimulationSession.status)
        )
    ).all()
    stats: dict[uuid.UUID, tuple[int, int]] = {}
    for aid, st, n in rows:
        total, ended = stats.get(aid, (0, 0))
        stats[aid] = (total + n, ended + (n if st == "ended" else 0))
    return stats


async def _submitted_at(db: AsyncSession, assignment_ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    """assignment_id -> data/hora da submissão (só anamneses submetidas; rascunho não aparece)."""
    if not assignment_ids:
        return {}
    rows = await db.execute(
        select(AnamneseSubmission.assignment_id, AnamneseSubmission.submitted_at).where(
            AnamneseSubmission.assignment_id.in_(assignment_ids), AnamneseSubmission.submitted_at.is_not(None)
        )
    )
    return {aid: at for aid, at in rows.all()}


async def _task_outs(db: AsyncSession, tasks: list[ClassTask]) -> list[TaskOut]:
    if not tasks:
        return []
    ids = [t.id for t in tasks]
    pool_rows = (
        await db.execute(
            select(ClassTaskPatient.task_id, VirtualPatient)
            .join(VirtualPatient, VirtualPatient.id == ClassTaskPatient.patient_id)
            .where(ClassTaskPatient.task_id.in_(ids))
            .order_by(VirtualPatient.case_number)
        )
    ).all()
    assign_rows = (
        await db.execute(
            select(TaskAssignment, User.full_name, VirtualPatient)
            .join(User, User.id == TaskAssignment.student_id)
            .join(VirtualPatient, VirtualPatient.id == TaskAssignment.patient_id)
            .where(TaskAssignment.task_id.in_(ids))
            .order_by(User.full_name)
        )
    ).all()
    stats = await _session_stats(db, [a.id for a, _, _ in assign_rows])
    submitted = await _submitted_at(db, [a.id for a, _, _ in assign_rows])
    out = []
    for t in tasks:
        items = []
        for a, student_name, patient in assign_rows:
            if a.task_id != t.id:
                continue
            total, ended = stats.get(a.id, (0, 0))
            items.append(AssignmentOut(
                id=str(a.id), student_id=str(a.student_id), student_name=student_name, patient=_brief(patient),
                sessions=total, state=service.progress_state(total, ended, a.id in submitted),
                submitted_at=submitted.get(a.id),
            ))
        out.append(TaskOut(
            id=str(t.id), class_id=str(t.class_id), title=t.title, instructions=t.instructions, due_at=t.due_at,
            mode=t.mode, status=t.status, overdue=service.is_overdue(t),
            pool=[_brief(p) for tid, p in pool_rows if tid == t.id],
            assignments=items, done_count=sum(1 for i in items if i.state == "done"),
        ))
    return out


async def _valid_patients(db: AsyncSession, ids: set[uuid.UUID]) -> None:
    found = set((await db.execute(
        select(VirtualPatient.id).where(VirtualPatient.id.in_(ids), VirtualPatient.is_active == True)  # noqa: E712
    )).scalars().all())
    if found != ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Paciente inválido")


# ── equipe ───────────────────────────────────────────────

@router.post("/classes/{class_id}/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
async def create_task(
    class_id: uuid.UUID, body: TaskCreate, background: BackgroundTasks,
    actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db),
):
    await _class_or_404(db, class_id)
    if not await class_service.can_manage_class(db, actor, class_id):
        raise _forbidden()
    students = await service.approved_student_ids(db, class_id)

    plan: dict[uuid.UUID, uuid.UUID] = {}
    pool: list[uuid.UUID] = []
    if body.mode == RANDOM:
        pool = list(dict.fromkeys(body.patient_ids))
        if not pool:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Escolha ao menos um paciente")
        await _valid_patients(db, set(pool))
        plan = service.draw_patients(students, pool)
    else:
        if not body.assignments:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Atribua ao menos um aluno")
        seen = [a.student_id for a in body.assignments]
        if len(set(seen)) != len(seen):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Aluno repetido na tarefa")
        if not set(seen) <= set(students):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Há aluno que não está matriculado na turma")
        await _valid_patients(db, {a.patient_id for a in body.assignments})
        plan = {a.student_id: a.patient_id for a in body.assignments}

    task = ClassTask(
        id=uuid.uuid4(), class_id=class_id, title=body.title.strip(),
        instructions=(body.instructions or "").strip() or None, due_at=body.due_at,
        mode=body.mode, status=OPEN, created_by=actor.id,
    )
    db.add(task)
    await db.flush()
    for pid in pool:
        db.add(ClassTaskPatient(task_id=task.id, patient_id=pid))
    new_ids: list[uuid.UUID] = []
    for sid, pid in plan.items():
        aid = uuid.uuid4()
        new_ids.append(aid)
        db.add(TaskAssignment(id=aid, task_id=task.id, student_id=sid, patient_id=pid))
    await db.commit()
    # E-mail em segundo plano, depois da resposta: se falhar, a tarefa já está criada.
    background.add_task(notify_task_assigned, new_ids)
    return (await _task_outs(db, [task]))[0]


@router.get("/classes/{class_id}/tasks", response_model=list[TaskOut])
async def list_tasks(class_id: uuid.UUID, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    await _class_or_404(db, class_id)
    if not await class_service.can_manage_class(db, actor, class_id):
        raise _forbidden()
    tasks = (
        await db.execute(select(ClassTask).where(ClassTask.class_id == class_id).order_by(ClassTask.created_at.desc()))
    ).scalars().all()
    return await _task_outs(db, list(tasks))


@router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: uuid.UUID, body: TaskUpdate, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)
):
    task = await _task_or_404(db, task_id)
    if not await class_service.can_manage_class(db, actor, task.class_id):
        raise _forbidden()
    if body.status is not None:
        if body.status not in (OPEN, CLOSED):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Status inválido")
        task.status = body.status
    if body.title is not None:
        task.title = body.title.strip()
    if body.instructions is not None:
        task.instructions = body.instructions.strip() or None
    if "due_at" in body.model_fields_set:
        task.due_at = body.due_at
    await db.commit()
    return (await _task_outs(db, [task]))[0]


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: uuid.UUID, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    """Remove a tarefa e as atribuições. As simulações já feitas ficam (perdem só o vínculo); com anamneses
    submetidas ou em rascunho a exclusão é recusada."""
    task = await _task_or_404(db, task_id)
    if not await class_service.can_manage_class(db, actor, task.class_id):
        raise _forbidden()
    submissions = await db.execute(
        select(AnamneseSubmission.id)
        .join(TaskAssignment, TaskAssignment.id == AnamneseSubmission.assignment_id)
        .where(TaskAssignment.task_id == task.id)
        .limit(1)
    )
    if submissions.first() is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Esta tarefa já tem anamneses dos alunos e não pode ser excluída. Encerre a tarefa para manter o histórico.",
        )
    await db.execute(delete(TaskAssignment).where(TaskAssignment.task_id == task.id))
    await db.execute(delete(ClassTaskPatient).where(ClassTaskPatient.task_id == task.id))
    await db.delete(task)
    await db.commit()


@router.put("/tasks/{task_id}/assignments", response_model=TaskOut)
async def set_assignment(
    task_id: uuid.UUID, body: AssignmentIn, background: BackgroundTasks,
    actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db),
):
    """Atribui (ou troca) o paciente de um aluno. Não troca depois que o aluno já conversou."""
    task = await _task_or_404(db, task_id)
    if not await class_service.can_manage_class(db, actor, task.class_id):
        raise _forbidden()
    if body.student_id not in await service.approved_student_ids(db, task.class_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "O aluno não está matriculado na turma")
    await _valid_patients(db, {body.patient_id})
    existing = (
        await db.execute(
            select(TaskAssignment).where(TaskAssignment.task_id == task.id, TaskAssignment.student_id == body.student_id)
        )
    ).scalar_one_or_none()
    new_id: Optional[uuid.UUID] = None
    if existing is None:
        new_id = uuid.uuid4()
        db.add(TaskAssignment(id=new_id, task_id=task.id, student_id=body.student_id, patient_id=body.patient_id))
    elif existing.patient_id != body.patient_id:
        total, _ = (await _session_stats(db, [existing.id])).get(existing.id, (0, 0))
        if total > 0:
            raise HTTPException(status.HTTP_409_CONFLICT, "O aluno já conversou com este paciente; não dá para trocar")
        existing.patient_id = body.patient_id
    await db.commit()
    if new_id is not None:  # aluno que ainda não tinha esta tarefa
        background.add_task(notify_task_assigned, [new_id])
    return (await _task_outs(db, [task]))[0]


# ── aluno ────────────────────────────────────────────────

@router.get("/tasks/mine", response_model=list[MyAssignmentOut])
async def my_tasks(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Tarefas do aluno com o paciente atribuído e se ainda dá para iniciar uma conversa."""
    return await my_assignments(db, user)


async def my_assignments(db: AsyncSession, user: User, class_id: Optional[uuid.UUID] = None) -> list[MyAssignmentOut]:
    """Atribuições do aluno (todas, ou só as de uma turma), com o paciente e se ainda dá para conversar."""
    stmt = (
        select(TaskAssignment, ClassTask, SchoolClass, VirtualPatient)
        .join(ClassTask, ClassTask.id == TaskAssignment.task_id)
        .join(SchoolClass, SchoolClass.id == ClassTask.class_id)
        .join(VirtualPatient, VirtualPatient.id == TaskAssignment.patient_id)
        .where(TaskAssignment.student_id == user.id)
        .order_by(ClassTask.created_at.desc())
    )
    if class_id is not None:
        stmt = stmt.where(ClassTask.class_id == class_id)
    rows = (await db.execute(stmt)).all()
    ids = [a.id for a, _, _, _ in rows]
    stats = await _session_stats(db, ids)
    submitted = await _submitted_at(db, ids)
    last: dict[uuid.UUID, uuid.UUID] = {}
    if ids:
        for sid, aid in (await db.execute(
            select(SimulationSession.id, SimulationSession.assignment_id)
            .where(SimulationSession.assignment_id.in_(ids))
            .order_by(SimulationSession.started_at)
        )).all():
            last[aid] = sid
    out = []
    for a, task, school_class, patient in rows:
        total, ended = stats.get(a.id, (0, 0))
        overdue = service.is_overdue(task)
        state = service.progress_state(total, ended, a.id in submitted)
        out.append(MyAssignmentOut(
            id=str(a.id), task_id=str(task.id), task_title=task.title, instructions=task.instructions,
            due_at=task.due_at, class_title=f"{school_class.period} - {school_class.name}" if school_class.period else school_class.name,
            state=state, overdue=overdue and state != "done", can_start=task.status == OPEN and not overdue,
            patient=_brief(patient), last_session_id=str(last[a.id]) if a.id in last else None,
            submitted_at=submitted.get(a.id), can_write=task.status == OPEN and not overdue,
            has_interview=total > 0,
        ))
    return out
