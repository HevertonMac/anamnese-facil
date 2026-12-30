"""Anamnese redigida pelo aluno: campos, rascunho, regras de submissão e acesso."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AnamneseSubmission, ClassTask, ConversationMessage, SimulationSession, TaskAssignment, User,
)
from app.modules.classes.service import can_manage_class
from app.modules.tasks.service import OPEN, is_overdue, submitted_assignment_ids  # noqa: F401 (reexport)

# Campos do formulário, na ordem da tela. Alinhados às seções do modelo de caso
# (case_template.build_chunk_sections), sem nenhum conteúdo do caso:
#   identificacao            ↔ identificacao
#   queixa_principal         ↔ queixa_principal
#   historia_doenca_atual    ↔ historia_doenca_atual
#   antecedentes_pessoais    ↔ historia_fisiologica + historia_patologica (+ medicações em uso)
#   antecedentes_familiares  ↔ historia_familiar
#   habitos_condicoes_vida   ↔ historia_social
#   revisao_sistemas         ↔ interrogatorio_complementar
FIELDS: list[tuple[str, str]] = [
    ("identificacao", "Identificação"),
    ("queixa_principal", "Queixa principal"),
    ("historia_doenca_atual", "História da doença atual"),
    ("antecedentes_pessoais", "Antecedentes pessoais"),
    ("antecedentes_familiares", "Antecedentes familiares"),
    ("habitos_condicoes_vida", "Hábitos e condições de vida"),
    ("revisao_sistemas", "Revisão de sistemas"),
]
FIELD_KEYS = [k for k, _ in FIELDS]
MAX_FIELD_CHARS = 8000


def clean_fields(raw: dict) -> dict[str, str]:
    """Só as chaves conhecidas, como texto. Chave desconhecida é rejeitada (nada entra por engano)."""
    unknown = set(raw) - set(FIELD_KEYS)
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Campo desconhecido: {sorted(unknown)[0]}")
    out: dict[str, str] = {}
    for key in FIELD_KEYS:
        value = raw.get(key, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"O campo {key} deve ser texto")
        if len(value) > MAX_FIELD_CHARS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"O campo {key} passa de {MAX_FIELD_CHARS} caracteres")
        out[key] = value
    return out


async def get_my_assignment(db: AsyncSession, user: User, assignment_id: uuid.UUID) -> tuple[TaskAssignment, ClassTask]:
    """Atribuição do próprio aluno. De outro aluno (ou inexistente): 404, sem revelar que existe."""
    assignment = await db.get(TaskAssignment, assignment_id)
    if assignment is None or assignment.student_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tarefa não encontrada")
    task = await db.get(ClassTask, assignment.task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tarefa não encontrada")
    return assignment, task


async def get_reviewable_assignment(db: AsyncSession, user: User, assignment_id: uuid.UUID) -> tuple[TaskAssignment, ClassTask]:
    """Atribuição que o usuário pode revisar: só quem gere a turma da tarefa (ou admin)."""
    assignment = await db.get(TaskAssignment, assignment_id)
    task = await db.get(ClassTask, assignment.task_id) if assignment else None
    if assignment is None or task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tarefa não encontrada")
    if not await can_manage_class(db, user, task.class_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Você não pode ver as submissões desta turma")
    return assignment, task


def can_edit(task: ClassTask) -> bool:
    """Edita e reenvia enquanto a tarefa está aberta e o prazo não passou."""
    return task.status == OPEN and not is_overdue(task)


def require_editable(task: ClassTask) -> None:
    if task.status != OPEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta tarefa está encerrada")
    if is_overdue(task):
        raise HTTPException(status.HTTP_409_CONFLICT, "O prazo desta tarefa terminou")


async def get_submission(db: AsyncSession, assignment_id: uuid.UUID) -> Optional[AnamneseSubmission]:
    return (await db.execute(
        select(AnamneseSubmission).where(AnamneseSubmission.assignment_id == assignment_id)
    )).scalar_one_or_none()


async def has_interviewed(db: AsyncSession, assignment_id: uuid.UUID) -> bool:
    """O aluno já conversou com o paciente (ao menos uma fala dele em alguma sessão da atribuição)?"""
    n = (await db.execute(
        select(func.count())
        .select_from(ConversationMessage)
        .join(SimulationSession, SimulationSession.id == ConversationMessage.session_id)
        .where(SimulationSession.assignment_id == assignment_id, ConversationMessage.role == "user")
    )).scalar()
    return bool(n)


async def save_draft(db: AsyncSession, assignment: TaskAssignment, fields: dict[str, str]) -> AnamneseSubmission:
    sub = await get_submission(db, assignment.id)
    if sub is None:
        sub = AnamneseSubmission(id=uuid.uuid4(), assignment_id=assignment.id, draft=fields)
        db.add(sub)
    else:
        sub.draft = fields
    await db.commit()
    return sub


async def submit(db: AsyncSession, assignment: TaskAssignment, fields: dict[str, str]) -> AnamneseSubmission:
    if not await has_interviewed(db, assignment.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Converse com o paciente antes de submeter a anamnese")
    if not any(v.strip() for v in fields.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Escreva a anamnese antes de submeter")
    sub = await get_submission(db, assignment.id)
    if sub is None:
        sub = AnamneseSubmission(id=uuid.uuid4(), assignment_id=assignment.id)
        db.add(sub)
    sub.draft = fields
    sub.content = dict(fields)
    sub.submitted_at = datetime.now(timezone.utc)
    await db.commit()
    return sub
