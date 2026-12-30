"""Turmas: criação pela equipe docente e matrícula de alunos com aprovação.

Admin e coordenador gerem todas as turmas; professor, só as turmas em que é
responsável. O aluno pede matrícula nas turmas abertas e só usa a plataforma
depois de aprovado em ao menos uma.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import ClassEnrollment, ClassTask, ClassTeacher, SchoolClass, User
from app.modules.auth import roles
from app.modules.auth.router import get_current_user, require_staff
from app.modules.classes import service
from app.modules.notifications.service import notify_task_assigned
from app.modules.tasks import service as task_service
from app.modules.tasks.router import MyAssignmentOut, TaskOut, _task_outs, my_assignments
from app.modules.classes.service import APPROVED, CLOSED, OPEN, PENDING, REJECTED

router = APIRouter(prefix="/classes", tags=["classes"])


class ClassCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)  # disciplina
    period: str = Field(min_length=1, max_length=30)  # ex.: 2026.3
    teacher_ids: list[uuid.UUID] = []


class ClassUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=160)
    period: Optional[str] = Field(None, min_length=1, max_length=30)
    status: Optional[str] = None  # open | closed
    teacher_ids: Optional[list[uuid.UUID]] = None


class TeacherOut(BaseModel):
    id: str
    full_name: str


class ClassOut(BaseModel):
    id: str
    title: str  # "2026.3 - Anamnese em cavalos"
    name: str
    period: Optional[str] = None
    status: str
    teachers: list[TeacherOut] = []
    pending_count: int = 0
    approved_count: int = 0
    # Situação do pedido do aluno que consulta (None = ainda não pediu).
    my_enrollment: Optional[str] = None
    my_enrollment_id: Optional[str] = None


class EnrollmentOut(BaseModel):
    id: str
    student_id: str
    student_name: str
    student_email: str
    status: str
    created_at: Optional[datetime] = None


class ClassOverview(BaseModel):
    """Página da turma. `view` define o que vem preenchido: o aluno recebe só as próprias tarefas;
    a equipe recebe alunos, matrículas e todas as tarefas."""
    view: str  # student | staff
    info: ClassOut
    my_tasks: list[MyAssignmentOut] = []
    enrollments: list[EnrollmentOut] = []
    tasks: list[TaskOut] = []


def _title(c: SchoolClass) -> str:
    return f"{c.period} - {c.name}" if c.period else c.name


def _forbidden(detail: str = "Você não pode gerenciar esta turma") -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, detail)


async def _get_class(db: AsyncSession, class_id: uuid.UUID) -> SchoolClass:
    school_class = await db.get(SchoolClass, class_id)
    if school_class is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Turma não encontrada")
    return school_class


async def _set_teachers(db: AsyncSession, school_class: SchoolClass, teacher_ids: list[uuid.UUID]) -> None:
    """Troca os responsáveis; só contas ativas da equipe docente podem ser responsáveis."""
    ids = set(teacher_ids)
    if ids:
        found = (
            await db.execute(
                select(User.id).where(User.id.in_(ids), User.status == roles.ACTIVE, User.role.in_(roles.STAFF_ROLES))
            )
        ).scalars().all()
        if set(found) != ids:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Responsável inválido")
    await db.execute(delete(ClassTeacher).where(ClassTeacher.class_id == school_class.id))
    for tid in ids:
        db.add(ClassTeacher(class_id=school_class.id, teacher_id=tid))


async def _build_out(
    db: AsyncSession, classes: list[SchoolClass], student: Optional[User] = None
) -> list[ClassOut]:
    if not classes:
        return []
    ids = [c.id for c in classes]
    teacher_rows = (
        await db.execute(
            select(ClassTeacher.class_id, User.id, User.full_name)
            .join(User, User.id == ClassTeacher.teacher_id)
            .where(ClassTeacher.class_id.in_(ids))
            .order_by(User.full_name)
        )
    ).all()
    count_rows = (
        await db.execute(
            select(ClassEnrollment.class_id, ClassEnrollment.status, func.count())
            .where(ClassEnrollment.class_id.in_(ids))
            .group_by(ClassEnrollment.class_id, ClassEnrollment.status)
        )
    ).all()
    mine: dict[uuid.UUID, tuple[str, uuid.UUID]] = {}
    if student is not None:
        mine = {
            cid: (st, eid)
            for cid, st, eid in (await db.execute(
                select(ClassEnrollment.class_id, ClassEnrollment.status, ClassEnrollment.id).where(
                    ClassEnrollment.student_id == student.id, ClassEnrollment.class_id.in_(ids)
                )
            )).all()
        }
    out = []
    for c in classes:
        counts = {st: n for cid, st, n in count_rows if cid == c.id}
        out.append(ClassOut(
            id=str(c.id), title=_title(c), name=c.name, period=c.period, status=c.status,
            teachers=[TeacherOut(id=str(tid), full_name=name) for cid, tid, name in teacher_rows if cid == c.id],
            pending_count=counts.get(PENDING, 0),
            approved_count=counts.get(APPROVED, 0),
            my_enrollment=mine[c.id][0] if c.id in mine else None,
            my_enrollment_id=str(mine[c.id][1]) if c.id in mine else None,
        ))
    return out


# ── equipe docente ───────────────────────────────────────

@router.post("", response_model=ClassOut, status_code=status.HTTP_201_CREATED)
async def create_class(
    body: ClassCreate, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)
):
    school_class = SchoolClass(
        id=uuid.uuid4(), name=body.name.strip(),
        period=body.period.strip(), status=OPEN, created_by=actor.id,
    )
    db.add(school_class)
    await db.flush()
    teacher_ids = list(body.teacher_ids)
    # Professor que cria a turma passa a ser responsável por ela.
    if actor.role == roles.TEACHER and actor.id not in teacher_ids:
        teacher_ids.append(actor.id)
    await _set_teachers(db, school_class, teacher_ids)
    await db.commit()
    return (await _build_out(db, [school_class]))[0]


@router.get("", response_model=list[ClassOut])
async def list_classes(actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    """Turmas que o usuário gere: todas (admin/coordenador) ou só as dele (professor)."""
    stmt = select(SchoolClass).order_by(SchoolClass.period.desc(), SchoolClass.name)
    if actor.role == roles.TEACHER:
        stmt = stmt.join(ClassTeacher, ClassTeacher.class_id == SchoolClass.id).where(ClassTeacher.teacher_id == actor.id)
    classes = (await db.execute(stmt)).scalars().all()
    return await _build_out(db, list(classes))


@router.get("/teachers", response_model=list[TeacherOut])
async def list_teachers(actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    """Candidatos a responsável pela turma (equipe docente ativa)."""
    rows = (
        await db.execute(
            select(User).where(User.status == roles.ACTIVE, User.role.in_(roles.STAFF_ROLES)).order_by(User.full_name)
        )
    ).scalars().all()
    return [TeacherOut(id=str(u.id), full_name=u.full_name) for u in rows]


# ── aluno ────────────────────────────────────────────────

@router.get("/open", response_model=list[ClassOut])
async def open_classes(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Turmas abertas para pedir matrícula, com a situação do pedido do aluno."""
    classes = (
        await db.execute(select(SchoolClass).where(SchoolClass.status == OPEN).order_by(SchoolClass.period.desc(), SchoolClass.name))
    ).scalars().all()
    return await _build_out(db, list(classes), student=user)


@router.get("/mine", response_model=list[ClassOut])
async def my_classes(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Turmas em que o aluno pediu matrícula (qualquer situação)."""
    classes = (
        await db.execute(
            select(SchoolClass)
            .join(ClassEnrollment, ClassEnrollment.class_id == SchoolClass.id)
            .where(ClassEnrollment.student_id == user.id)
            .order_by(SchoolClass.name)
        )
    ).scalars().all()
    return await _build_out(db, list(classes), student=user)


@router.post("/{class_id}/enroll", response_model=ClassOut)
async def enroll(class_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if user.role != roles.STUDENT:
        raise _forbidden("Apenas alunos pedem matrícula")
    school_class = await _get_class(db, class_id)
    if school_class.status != OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta turma não está aberta para matrículas")
    existing = (
        await db.execute(
            select(ClassEnrollment).where(ClassEnrollment.class_id == class_id, ClassEnrollment.student_id == user.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.status != REJECTED:
            raise HTTPException(status.HTTP_409_CONFLICT, "Você já pediu matrícula nesta turma")
        # Pedido recusado pode ser refeito: volta para a fila.
        existing.status, existing.decided_by, existing.decided_at = PENDING, None, None
    else:
        db.add(ClassEnrollment(id=uuid.uuid4(), class_id=class_id, student_id=user.id, status=PENDING))
    await db.commit()
    return (await _build_out(db, [school_class], student=user))[0]


@router.delete("/enrollments/{enrollment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_enrollment(
    enrollment_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """O aluno desiste de um pedido de matrícula ainda pendente."""
    enrollment = await db.get(ClassEnrollment, enrollment_id)
    if enrollment is None or enrollment.student_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matrícula não encontrada")
    if enrollment.status != PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, "Só é possível cancelar um pedido ainda pendente")
    await db.delete(enrollment)
    await db.commit()


# ── gestão de uma turma ──────────────────────────────────

@router.get("/{class_id}/overview", response_model=ClassOverview)
async def class_overview(
    class_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Ambiente da turma. Aluno aprovado vê a turma e as próprias tarefas (nunca dados de colegas);
    quem gere a turma vê alunos, matrículas, tarefas e andamento. Os demais recebem 403."""
    school_class = await _get_class(db, class_id)
    if user.role == roles.STUDENT:
        enrollment = (
            await db.execute(
                select(ClassEnrollment.status).where(
                    ClassEnrollment.class_id == class_id, ClassEnrollment.student_id == user.id
                )
            )
        ).scalar_one_or_none()
        if enrollment != APPROVED:
            raise _forbidden("Você não está matriculado nesta turma")
        info = (await _build_out(db, [school_class], student=user))[0]
        info.pending_count = info.approved_count = 0  # contagem de colegas não é do aluno
        return ClassOverview(view="student", info=info, my_tasks=await my_assignments(db, user, class_id))
    if not await service.can_manage_class(db, user, class_id):
        raise _forbidden("Você não pode ver esta turma")
    info = (await _build_out(db, [school_class]))[0]
    enrollments = (
        await db.execute(
            select(ClassEnrollment, User)
            .join(User, User.id == ClassEnrollment.student_id)
            .where(ClassEnrollment.class_id == class_id)
            .order_by(User.full_name)
        )
    ).all()
    tasks = (
        await db.execute(select(ClassTask).where(ClassTask.class_id == class_id).order_by(ClassTask.created_at.desc()))
    ).scalars().all()
    return ClassOverview(
        view="staff", info=info,
        enrollments=[
            EnrollmentOut(id=str(e.id), student_id=str(u.id), student_name=u.full_name, student_email=u.email,
                          status=e.status, created_at=e.created_at)
            for e, u in enrollments
        ],
        tasks=await _task_outs(db, list(tasks)),
    )


@router.patch("/{class_id}", response_model=ClassOut)
async def update_class(
    class_id: uuid.UUID, body: ClassUpdate, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)
):
    school_class = await _get_class(db, class_id)
    if not await service.can_manage_class(db, actor, class_id):
        raise _forbidden()
    if body.status is not None:
        if body.status not in (OPEN, CLOSED):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Status inválido")
        school_class.status = body.status
    if body.name is not None:
        school_class.name = body.name.strip()
    if body.period is not None:
        school_class.period = body.period.strip()
    if body.teacher_ids is not None:
        teacher_ids = list(body.teacher_ids)
        # Professor não se remove da própria turma por engano.
        if actor.role == roles.TEACHER and actor.id not in teacher_ids:
            teacher_ids.append(actor.id)
        await _set_teachers(db, school_class, teacher_ids)
    await db.commit()
    return (await _build_out(db, [school_class]))[0]


@router.delete("/{class_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_class(
    class_id: uuid.UUID, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)
):
    """Exclui a turma só se ainda não houver histórico dos alunos; senão, orienta a encerrá-la."""
    school_class = await _get_class(db, class_id)
    if not await service.can_manage_class(db, actor, class_id):
        raise _forbidden()
    if await service.class_has_history(db, class_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Esta turma já tem conversas ou submissões de alunos e não pode ser excluída, para não perder "
            "o histórico. Encerre a turma (Fechar) para impedir novas matrículas e tarefas.",
        )
    await db.delete(school_class)  # tarefas, matrículas e responsáveis saem em cascata
    await db.commit()


@router.get("/{class_id}/enrollments", response_model=list[EnrollmentOut])
async def list_enrollments(
    class_id: uuid.UUID, actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)
):
    await _get_class(db, class_id)
    if not await service.can_manage_class(db, actor, class_id):
        raise _forbidden()
    rows = (
        await db.execute(
            select(ClassEnrollment, User)
            .join(User, User.id == ClassEnrollment.student_id)
            .where(ClassEnrollment.class_id == class_id)
            .order_by(ClassEnrollment.created_at)
        )
    ).all()
    return [
        EnrollmentOut(
            id=str(e.id), student_id=str(u.id), student_name=u.full_name, student_email=u.email,
            status=e.status, created_at=e.created_at,
        )
        for e, u in rows
    ]


async def _decide(
    enrollment_id: uuid.UUID, new_status: str, actor: User, db: AsyncSession, background: BackgroundTasks
) -> EnrollmentOut:
    enrollment = await db.get(ClassEnrollment, enrollment_id)
    if enrollment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matrícula não encontrada")
    if not await service.can_manage_class(db, actor, enrollment.class_id):
        raise _forbidden()
    enrollment.status = new_status
    enrollment.decided_by = actor.id
    enrollment.decided_at = datetime.now(timezone.utc)
    new_ids: list[uuid.UUID] = []
    if new_status == APPROVED:
        # Quem entra depois recebe as tarefas aleatórias que já estavam abertas na turma.
        await task_service.assign_new_student(db, enrollment.student_id, enrollment.class_id, new_ids)
    await db.commit()
    if new_ids:  # aprovado depois da criação da tarefa: também é avisado
        background.add_task(notify_task_assigned, new_ids)
    student = await db.get(User, enrollment.student_id)
    return EnrollmentOut(
        id=str(enrollment.id), student_id=str(enrollment.student_id),
        student_name=student.full_name if student else "", student_email=student.email if student else "",
        status=enrollment.status, created_at=enrollment.created_at,
    )


@router.post("/enrollments/{enrollment_id}/approve", response_model=EnrollmentOut)
async def approve_enrollment(
    enrollment_id: uuid.UUID, background: BackgroundTasks,
    actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db),
):
    return await _decide(enrollment_id, APPROVED, actor, db, background)


@router.post("/enrollments/{enrollment_id}/reject", response_model=EnrollmentOut)
async def reject_enrollment(
    enrollment_id: uuid.UUID, background: BackgroundTasks,
    actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db),
):
    return await _decide(enrollment_id, REJECTED, actor, db, background)
