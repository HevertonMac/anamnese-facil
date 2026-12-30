"""
SQLAlchemy models for Ausculta platform.
Uses pgvector for semantic search on clinical knowledge chunks.
"""
from __future__ import annotations

import uuid
import enum
from datetime import datetime
from typing import Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class EixoA(str, enum.Enum):
    cardiovascular = "cardiovascular"
    respiratorio = "respiratorio"
    gastrointestinal = "gastrointestinal"
    neurologico = "neurologico"
    musculoesqueletico = "musculoesqueletico"
    endocrino_metabolico = "endocrino_metabolico"
    geniturinario = "geniturinario"
    infectoparasitario = "infectoparasitario"
    clinica_cirurgica = "clinica_cirurgica"
    psiquiatria_saude_mental = "psiquiatria_saude_mental"
    oncologia = "oncologia"
    hematologia = "hematologia"
    ginecologia_obstetricia = "ginecologia_obstetricia"


class EixoB(str, enum.Enum):
    colaborativo = "colaborativo"
    ansioso = "ansioso"
    resistente = "resistente"
    confuso = "confuso"
    minimizador = "minimizador"


class EixoC(str, enum.Enum):
    baixo_letramento_vulneravel = "baixo_letramento_vulneravel"
    alto_letramento_bom_acesso = "alto_letramento_bom_acesso"
    medio_letramento_media = "medio_letramento_media"
    pediatrico = "pediatrico"


class ComplexidadeEnum(str, enum.Enum):
    baixa = "baixa"
    media = "media"
    alta = "alta"


class SexoEnum(str, enum.Enum):
    M = "M"
    F = "F"


class VirtualPatient(Base):
    """Core model for a virtual patient case."""
    __tablename__ = "virtual_patients"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    eixo_a: Mapped[str] = mapped_column(Enum(EixoA, name="eixo_a_enum"), nullable=False)
    eixo_a_secundario: Mapped[Optional[str]] = mapped_column(Enum(EixoA, name="eixo_a_enum"), nullable=True)
    eixo_b: Mapped[str] = mapped_column(Enum(EixoB, name="eixo_b_enum"), nullable=False)
    eixo_c: Mapped[str] = mapped_column(Enum(EixoC, name="eixo_c_enum"), nullable=False)
    complexidade: Mapped[str] = mapped_column(Enum(ComplexidadeEnum, name="complexidade_enum"), nullable=False)
    nome: Mapped[str] = mapped_column(String(100), nullable=False)
    idade: Mapped[int] = mapped_column(Integer, nullable=False)
    sexo: Mapped[str] = mapped_column(Enum(SexoEnum, name="sexo_enum"), nullable=False)
    queixa_principal: Mapped[str] = mapped_column(Text, nullable=False)
    diagnostico_principal: Mapped[str] = mapped_column(String(200), nullable=False)
    case_data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Origem do cadastro: "gerado" (IA), "manual" (formulário ou importação de .docx).
    origem: Mapped[str] = mapped_column(String(20), default="manual", server_default="manual", nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    knowledge_chunks: Mapped[list["KnowledgeChunk"]] = relationship(back_populates="patient", cascade="all, delete-orphan")
    simulation_sessions: Mapped[list["SimulationSession"]] = relationship(back_populates="patient")


class KnowledgeChunk(Base):
    """Chunked text from clinical cases, stored with embeddings for RAG."""
    __tablename__ = "knowledge_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("virtual_patients.id", ondelete="CASCADE"))
    section: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[Optional[list[float]]] = mapped_column(Vector(1536), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    patient: Mapped[VirtualPatient] = relationship(back_populates="knowledge_chunks")

    __table_args__ = (
        UniqueConstraint("patient_id", "section", "chunk_index", name="uq_chunk_position"),
    )


class User(Base):
    """Platform user (student or instructor)."""
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    # Legado do login por senha; contas Google não têm senha.
    hashed_password: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # admin | coordinator | teacher | student; nulo enquanto a conta está pendente
    role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Login com Google e fluxo de aprovação
    google_sub: Mapped[Optional[str]] = mapped_column(String(64), unique=True, index=True, nullable=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # pending | active | rejected | disabled
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    requested_role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    simulation_sessions: Mapped[list["SimulationSession"]] = relationship(back_populates="student")


class SimulationSession(Base):
    """A student's anamnesis simulation session with a virtual patient."""
    __tablename__ = "simulation_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("virtual_patients.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Contexto do chat, para reproduzir/analisar a conversa depois
    provider: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    temperature: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Acompanhante (ex.: mãe). Nulos quando o caso não tem acompanhante; presente=True até o aluno pedir que saia.
    acompanhante_label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    acompanhante_presente: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    # Tarefa que originou a sessão (aluno só conversa com pacientes atribuídos por tarefa).
    assignment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("task_assignments.id", ondelete="SET NULL"), nullable=True, index=True
    )

    patient: Mapped[VirtualPatient] = relationship(back_populates="simulation_sessions")
    student: Mapped[User] = relationship(back_populates="simulation_sessions")
    messages: Mapped[list["ConversationMessage"]] = relationship(back_populates="session", cascade="all, delete-orphan")
    evaluation: Mapped[Optional["EvaluationReport"]] = relationship(back_populates="session", uselist=False)


class ConversationMessage(Base):
    """Individual message in a simulation conversation."""
    __tablename__ = "conversation_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("simulation_sessions.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped[SimulationSession] = relationship(back_populates="messages")


class EvaluationReport(Base):
    """Automated evaluation of a completed simulation session."""
    __tablename__ = "evaluation_reports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("simulation_sessions.id"), unique=True)
    score_overall: Mapped[Optional[float]] = mapped_column(nullable=True)
    score_identificacao: Mapped[Optional[float]] = mapped_column(nullable=True)
    score_hda: Mapped[Optional[float]] = mapped_column(nullable=True)
    score_antecedentes: Mapped[Optional[float]] = mapped_column(nullable=True)
    score_sistemico: Mapped[Optional[float]] = mapped_column(nullable=True)
    evaluation_data: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    feedback_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped[SimulationSession] = relationship(back_populates="evaluation")


class SchoolClass(Base):
    """Turma (= disciplina): alunos pedem matrícula, professores aprovam."""
    __tablename__ = "classes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)  # nome da disciplina/turma
    period: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # ex.: 2026.1
    # open | closed
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClassTeacher(Base):
    """Professor responsável por uma turma (uma turma pode ter vários)."""
    __tablename__ = "class_teachers"

    class_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"), primary_key=True
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


class ClassEnrollment(Base):
    """Pedido de matrícula de um aluno em uma turma."""
    __tablename__ = "class_enrollments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    # pending | approved | rejected
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("class_id", "student_id", name="uq_enrollment_class_student"),)


class ClassTask(Base):
    """Tarefa de uma turma: atribui pacientes virtuais aos alunos."""
    __tablename__ = "class_tasks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # random: sorteia entre o conjunto de pacientes para todos os alunos (inclusive os que entrarem depois)
    # manual: o professor escolhe o paciente de cada aluno
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    # open | closed
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClassTaskPatient(Base):
    """Conjunto de pacientes de onde o sorteio de uma tarefa aleatória sai."""
    __tablename__ = "class_task_patients"

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("class_tasks.id", ondelete="CASCADE"), primary_key=True
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("virtual_patients.id", ondelete="CASCADE"), primary_key=True
    )


class TaskAssignment(Base):
    """Paciente atribuído a um aluno em uma tarefa."""
    __tablename__ = "task_assignments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("class_tasks.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("virtual_patients.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("task_id", "student_id", name="uq_assignment_task_student"),)


class RefreshToken(Base):
    """Token de renovação de sessão (opaco; só o hash SHA-256 fica no banco). Rotativo."""
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnamneseSubmission(Base):
    """Anamnese redigida pelo aluno para uma atribuição (uma por atribuição).

    `draft` é o texto em edição (visível só ao aluno). `content` é a cópia congelada no último envio
    (é o que o professor lê); `submitted_at` marca a data e hora desse envio.
    """
    __tablename__ = "anamnese_submissions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    assignment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("task_assignments.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    draft: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    content: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EmailLog(Base):
    """Registro de e-mails de notificação. A restrição única (tipo, atribuição) impede enviar duas vezes."""
    __tablename__ = "email_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # task_assigned | deadline_reminder
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    assignment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("task_assignments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recipient: Mapped[str] = mapped_column(String(255), nullable=False)
    # pending | sent | failed
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("kind", "assignment_id", name="uq_email_log_kind_assignment"),)
