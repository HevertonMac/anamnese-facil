"""Anamnese do aluno: redigir (rascunho automático), submeter e, para o professor, ler ao lado da conversa.

O aluno só acessa a própria atribuição. O professor só lê o conteúdo SUBMETIDO (nunca o rascunho) e a
conversa, sem o system_prompt (que carrega o gabarito do caso).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import ClassTask, ConversationMessage, SimulationSession, TaskAssignment, User, VirtualPatient
from app.modules.anamnese import service
from app.modules.auth.router import get_current_user, require_staff

router = APIRouter(prefix="/anamnese", tags=["anamnese"])


class FieldSpec(BaseModel):
    key: str
    label: str


class MessageView(BaseModel):
    id: str
    role: str
    content: str
    created_at: Optional[datetime] = None


class SessionView(BaseModel):
    id: str
    status: str
    started_at: Optional[datetime] = None
    messages: list[MessageView] = []


class TaskBrief(BaseModel):
    id: str
    title: str
    instructions: Optional[str] = None
    due_at: Optional[datetime] = None
    status: str


class PatientBrief(BaseModel):
    id: str
    case_number: int
    nome: str
    idade: int


class DraftIn(BaseModel):
    fields: dict[str, Optional[str]]


class SubmitIn(BaseModel):
    fields: Optional[dict[str, Optional[str]]] = None  # omitido = envia o rascunho salvo


class Workspace(BaseModel):
    assignment_id: str
    task: TaskBrief
    patient: PatientBrief
    field_specs: list[FieldSpec]
    draft: dict[str, str]
    draft_saved_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    submitted_content: Optional[dict[str, str]] = None  # o que foi enviado por último (para avisar de alterações pendentes)
    can_edit: bool
    has_interview: bool
    sessions: list[SessionView]


class DraftSaved(BaseModel):
    saved_at: datetime
    submitted_at: Optional[datetime] = None


class Submitted(BaseModel):
    submitted_at: datetime


class Review(BaseModel):
    assignment_id: str
    student_name: str
    task: TaskBrief
    patient: PatientBrief
    field_specs: list[FieldSpec]
    submitted_at: Optional[datetime] = None
    content: Optional[dict[str, str]] = None  # só o conteúdo submetido; nunca o rascunho
    sessions: list[SessionView]


def _specs() -> list[FieldSpec]:
    return [FieldSpec(key=k, label=label) for k, label in service.FIELDS]


def _task_brief(t: ClassTask) -> TaskBrief:
    return TaskBrief(id=str(t.id), title=t.title, instructions=t.instructions, due_at=t.due_at, status=t.status)


async def _patient_brief(db: AsyncSession, patient_id: uuid.UUID) -> PatientBrief:
    p = await db.get(VirtualPatient, patient_id)
    return PatientBrief(id=str(p.id), case_number=p.case_number, nome=p.nome, idade=p.idade)


async def _conversation(db: AsyncSession, assignment_id: uuid.UUID) -> list[SessionView]:
    """Sessões da atribuição com as mensagens. Colunas explícitas: o system_prompt nunca é lido."""
    sessions = (await db.execute(
        select(SimulationSession.id, SimulationSession.status, SimulationSession.started_at)
        .where(SimulationSession.assignment_id == assignment_id)
        .order_by(SimulationSession.started_at)
    )).all()
    if not sessions:
        return []
    msgs = (await db.execute(
        select(ConversationMessage.id, ConversationMessage.session_id, ConversationMessage.role,
               ConversationMessage.content, ConversationMessage.created_at)
        .where(ConversationMessage.session_id.in_([s[0] for s in sessions]))
        .order_by(ConversationMessage.created_at)
    )).all()
    return [
        SessionView(
            id=str(sid), status=st, started_at=started,
            messages=[MessageView(id=str(m[0]), role=m[2], content=m[3], created_at=m[4]) for m in msgs if m[1] == sid],
        )
        for sid, st, started in sessions
    ]


# ── aluno ────────────────────────────────────────────────

@router.get("/assignments/{assignment_id}", response_model=Workspace)
async def workspace(assignment_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    assignment, task = await service.get_my_assignment(db, user, assignment_id)
    sub = await service.get_submission(db, assignment.id)
    sessions = await _conversation(db, assignment.id)
    return Workspace(
        assignment_id=str(assignment.id), task=_task_brief(task), patient=await _patient_brief(db, assignment.patient_id),
        field_specs=_specs(),
        draft={k: (sub.draft or {}).get(k, "") if sub else "" for k in service.FIELD_KEYS},
        draft_saved_at=sub.updated_at if sub else None,
        submitted_at=sub.submitted_at if sub else None,
        submitted_content=({k: (sub.content or {}).get(k, "") for k in service.FIELD_KEYS}
                           if sub and sub.submitted_at else None),
        can_edit=service.can_edit(task),
        has_interview=any(m.role == "user" for s in sessions for m in s.messages),
        sessions=sessions,
    )


@router.put("/assignments/{assignment_id}/draft", response_model=DraftSaved)
async def save_draft(
    assignment_id: uuid.UUID, body: DraftIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Salva o rascunho (o frontend chama sozinho enquanto o aluno digita). Nada é preenchido pelo servidor."""
    assignment, task = await service.get_my_assignment(db, user, assignment_id)
    service.require_editable(task)
    sub = await service.save_draft(db, assignment, service.clean_fields(body.fields))
    return DraftSaved(saved_at=datetime.now(timezone.utc), submitted_at=sub.submitted_at)


@router.post("/assignments/{assignment_id}/submit", response_model=Submitted)
async def submit(
    assignment_id: uuid.UUID, body: SubmitIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Submete (ou reenvia) a anamnese. Exige conversa com o paciente, tarefa aberta e prazo não vencido."""
    assignment, task = await service.get_my_assignment(db, user, assignment_id)
    service.require_editable(task)
    if body.fields is not None:
        fields = service.clean_fields(body.fields)
    else:
        sub = await service.get_submission(db, assignment.id)
        fields = service.clean_fields(dict(sub.draft or {})) if sub else service.clean_fields({})
    sub = await service.submit(db, assignment, fields)
    return Submitted(submitted_at=sub.submitted_at)


# ── professor ────────────────────────────────────────────

@router.get("/assignments/{assignment_id}/review", response_model=Review)
async def review(assignment_id: uuid.UUID, user: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    assignment, task = await service.get_reviewable_assignment(db, user, assignment_id)
    sub = await service.get_submission(db, assignment.id)
    student = await db.get(User, assignment.student_id)
    submitted = sub is not None and sub.submitted_at is not None
    return Review(
        assignment_id=str(assignment.id), student_name=student.full_name if student else "",
        task=_task_brief(task), patient=await _patient_brief(db, assignment.patient_id), field_specs=_specs(),
        submitted_at=sub.submitted_at if submitted else None,
        content={k: (sub.content or {}).get(k, "") for k in service.FIELD_KEYS} if submitted else None,
        sessions=await _conversation(db, assignment.id),
    )
