"""Resposta agregada da tela inicial do docente."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class PendingItem(BaseModel):
    student_id: str
    student_name: str
    class_id: str
    class_title: str
    task_id: Optional[str] = None
    task_title: Optional[str] = None
    due_at: Optional[datetime] = None
    enrollment_id: Optional[str] = None


class PendingGroup(BaseModel):
    count: int = 0
    items: list[PendingItem] = []  # limitada; `count` é o total real


class Pending(BaseModel):
    enrollments: PendingGroup = PendingGroup()   # matrículas aguardando aprovação
    not_started: PendingGroup = PendingGroup()   # aluno sem iniciar tarefa aberta que vence em até 3 dias
    unassigned: PendingGroup = PendingGroup()    # aluno aprovado sem paciente em tarefa aberta


class TaskProgress(BaseModel):
    id: str
    title: str
    class_id: str
    class_title: str
    due_at: Optional[datetime] = None
    overdue: bool = False
    done_count: int = 0
    total: int = 0


class RecentConversation(BaseModel):
    session_id: str
    student_name: str
    patient_name: str
    case_number: int
    task_title: str
    class_title: str
    started_at: datetime
    questions: int = 0
    state: str  # in_progress | done


class SystemStats(BaseModel):
    """Métricas técnicas da base de conhecimento; só o admin recebe."""
    total_chunks: int = 0
    embedding_coverage: float = 0.0


class HomeOut(BaseModel):
    has_classes: bool = False
    pending: Pending = Pending()
    tasks: list[TaskProgress] = []
    recent: list[RecentConversation] = []
    system: Optional[SystemStats] = None
