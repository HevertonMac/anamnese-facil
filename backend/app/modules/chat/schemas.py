"""Pydantic schemas do chat."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class SessionCreate(BaseModel):
    # Aluno inicia pela atribuição da tarefa (o paciente vem dela); a equipe escolhe o paciente.
    patient_id: Optional[uuid.UUID] = None
    assignment_id: Optional[uuid.UUID] = None
    model: Optional[str] = None  # só admin; deve estar em CHAT_ALLOWED_MODELS


class MessageCreate(BaseModel):
    content: str = Field(min_length=1)


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SessionOut(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    student_id: uuid.UUID
    status: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    temperature: Optional[float] = None
    acompanhante_label: Optional[str] = None
    acompanhante_presente: Optional[bool] = None
    assignment_id: Optional[uuid.UUID] = None  # tarefa que originou a conversa

    model_config = {"from_attributes": True}


class AcompanhanteUpdate(BaseModel):
    presente: bool


class SessionDetail(SessionOut):
    system_prompt: Optional[str] = None  # preenchido só para admin
    messages: list[MessageOut] = []


class SendMessageResponse(BaseModel):
    user_message: MessageOut
    patient_message: MessageOut
