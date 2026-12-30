"""Tela inicial do docente: tudo em um número fixo de consultas, sem uma por turma.

Escopo igual ao de `can_manage_class`: admin e coordenador veem todas as turmas; professor, só as suas.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ClassEnrollment, ClassTask, ClassTeacher, ConversationMessage, KnowledgeChunk, SchoolClass,
    SimulationSession, TaskAssignment, User, VirtualPatient,
)
from app.modules.classes.service import APPROVED, PENDING
from app.modules.home.schemas import (
    HomeOut, Pending, PendingGroup, PendingItem, RecentConversation, SystemStats, TaskProgress,
)
from app.modules.tasks.router import _session_stats
from app.modules.tasks.service import submitted_assignment_ids
from app.modules.tasks.service import OPEN, is_overdue, progress_state

DEADLINE_DAYS = 3   # "vence em breve"
RECENT_LIMIT = 10
LIST_LIMIT = 50     # itens por lista de pendência (a contagem é sempre o total)
ALL_CLASSES = ("admin", "coordinator")


def class_title(name: str, period: Optional[str]) -> str:
    return f"{period} - {name}" if period else name


def scoped_classes_stmt(user: User):
    stmt = select(SchoolClass.id, SchoolClass.name, SchoolClass.period)
    if user.role not in ALL_CLASSES:
        stmt = stmt.join(ClassTeacher, ClassTeacher.class_id == SchoolClass.id).where(ClassTeacher.teacher_id == user.id)
    return stmt


def _group(items: list[PendingItem]) -> PendingGroup:
    return PendingGroup(count=len(items), items=items[:LIST_LIMIT])


async def _system_stats(db: AsyncSession) -> SystemStats:
    chunks = await db.scalar(select(func.count()).select_from(KnowledgeChunk)) or 0
    embedded = await db.scalar(
        select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.embedding.is_not(None))
    ) or 0
    return SystemStats(total_chunks=chunks, embedding_coverage=round(embedded / max(chunks, 1) * 100, 1))


async def build_home(db: AsyncSession, user: User) -> HomeOut:
    out = HomeOut()
    if user.role == "admin":
        out.system = await _system_stats(db)

    titles = {cid: class_title(name, period) for cid, name, period in (await db.execute(scoped_classes_stmt(user))).all()}
    if not titles:
        return out
    out.has_classes = True
    class_ids = list(titles)
    now = datetime.now(timezone.utc)

    # 1) matrículas aguardando aprovação
    enrollments = (await db.execute(
        select(ClassEnrollment.id, ClassEnrollment.class_id, User.id, User.full_name)
        .join(User, User.id == ClassEnrollment.student_id)
        .where(ClassEnrollment.class_id.in_(class_ids), ClassEnrollment.status == PENDING)
        .order_by(ClassEnrollment.created_at)
    )).all()
    pending_enrollments = [
        PendingItem(
            student_id=str(sid), student_name=name, class_id=str(cid), class_title=titles[cid], enrollment_id=str(eid)
        )
        for eid, cid, sid, name in enrollments
    ]

    # 2) tarefas abertas: prazo mais próximo primeiro, sem prazo por último
    tasks = list((await db.execute(
        select(ClassTask)
        .where(ClassTask.class_id.in_(class_ids), ClassTask.status == OPEN)
        .order_by(ClassTask.due_at.asc().nulls_last(), ClassTask.created_at)
    )).scalars().all())

    not_started: list[PendingItem] = []
    unassigned: list[PendingItem] = []
    progress: list[TaskProgress] = []
    if tasks:
        task_ids = [t.id for t in tasks]
        assignments = (await db.execute(
            select(TaskAssignment.id, TaskAssignment.task_id, TaskAssignment.student_id, User.full_name)
            .join(User, User.id == TaskAssignment.student_id)
            .where(TaskAssignment.task_id.in_(task_ids))
            .order_by(User.full_name)
        )).all()
        stats = await _session_stats(db, [a[0] for a in assignments])
        submitted = await submitted_assignment_ids(db, [a[0] for a in assignments])
        approved = (await db.execute(
            select(ClassEnrollment.class_id, User.id, User.full_name)
            .join(User, User.id == ClassEnrollment.student_id)
            .where(
                ClassEnrollment.class_id.in_({t.class_id for t in tasks}), ClassEnrollment.status == APPROVED
            )
            .order_by(User.full_name)
        )).all()

        by_task: dict[uuid.UUID, list[tuple]] = {}
        for aid, tid, sid, name in assignments:
            by_task.setdefault(tid, []).append((aid, sid, name))
        students_by_class: dict[uuid.UUID, list[tuple]] = {}
        for cid, sid, name in approved:
            students_by_class.setdefault(cid, []).append((sid, name))

        soon = now + timedelta(days=DEADLINE_DAYS)
        for t in tasks:
            rows = by_task.get(t.id, [])
            states = [progress_state(*stats.get(aid, (0, 0)), aid in submitted) for aid, _, _ in rows]
            progress.append(TaskProgress(
                id=str(t.id), title=t.title, class_id=str(t.class_id), class_title=titles[t.class_id],
                due_at=t.due_at, overdue=is_overdue(t), done_count=states.count("done"), total=len(rows),
            ))
            if t.due_at is not None and now <= t.due_at <= soon:
                for (aid, sid, name), state in zip(rows, states):
                    if state == "pending":
                        not_started.append(PendingItem(
                            student_id=str(sid), student_name=name, class_id=str(t.class_id),
                            class_title=titles[t.class_id], task_id=str(t.id), task_title=t.title, due_at=t.due_at,
                        ))
            assigned = {sid for _, sid, _ in rows}
            for sid, name in students_by_class.get(t.class_id, []):
                if sid not in assigned:
                    unassigned.append(PendingItem(
                        student_id=str(sid), student_name=name, class_id=str(t.class_id),
                        class_title=titles[t.class_id], task_id=str(t.id), task_title=t.title, due_at=t.due_at,
                    ))

    out.pending = Pending(
        enrollments=_group(pending_enrollments), not_started=_group(not_started), unassigned=_group(unassigned)
    )
    out.tasks = progress

    # 3) últimas conversas ligadas a tarefas (colunas escolhidas: nunca carrega o system_prompt)
    sessions = (await db.execute(
        select(
            SimulationSession.id, SimulationSession.status, SimulationSession.started_at,
            User.full_name, VirtualPatient.nome, VirtualPatient.case_number, ClassTask.title, ClassTask.class_id,
        )
        .join(User, User.id == SimulationSession.student_id)
        .join(VirtualPatient, VirtualPatient.id == SimulationSession.patient_id)
        .join(TaskAssignment, TaskAssignment.id == SimulationSession.assignment_id)
        .join(ClassTask, ClassTask.id == TaskAssignment.task_id)
        .where(ClassTask.class_id.in_(class_ids))
        .order_by(SimulationSession.started_at.desc())
        .limit(RECENT_LIMIT)
    )).all()
    if sessions:
        questions = dict((await db.execute(
            select(ConversationMessage.session_id, func.count())
            .where(ConversationMessage.session_id.in_([s[0] for s in sessions]), ConversationMessage.role == "user")
            .group_by(ConversationMessage.session_id)
        )).all())
        out.recent = [
            RecentConversation(
                session_id=str(sid), student_name=student, patient_name=patient, case_number=case_number,
                task_title=task_title, class_title=titles[cid], started_at=started, questions=questions.get(sid, 0),
                state="done" if st == "ended" else "in_progress",  # situação da CONVERSA (não da submissão)
            )
            for sid, st, started, student, patient, case_number, task_title, cid in sessions
        ]
    return out
