# backend/app/modules/knowledge_base/router.py
from __future__ import annotations
import logging
import uuid
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.database import get_db
from app.db.models import (
    AnamneseSubmission, ComplexidadeEnum, ConversationMessage, EixoA, EvaluationReport, KnowledgeChunk,
    SimulationSession, TaskAssignment, User, VirtualPatient,
)
from app.modules.auth.router import get_current_user, is_staff, require_admin, require_staff
from app.modules.tasks.service import is_patient_assigned
from app.schemas.patient import (
    KnowledgeSearchRequest, KnowledgeSearchResult,
    VirtualPatientCreate, VirtualPatientDetail, VirtualPatientResponse,
    VirtualPatientStudentDetail, VirtualPatientStudentItem,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/kb", tags=["knowledge_base"])


# Campos do case_data que o aluno pode ver (lista PERMITIDA: um campo novo nunca vaza por esquecimento).
STUDENT_CASE_FIELDS = ("identificacao", "contexto_aluno", "queixa_principal_texto")


async def _student_finished_case(db: AsyncSession, user: User, patient_id: uuid.UUID) -> bool:
    """O aluno só vê o gabarito do caso depois de SUBMETER a anamnese dele (encerrar a conversa não basta:
    senão daria para consultar o gabarito antes de redigir)."""
    row = await db.execute(
        select(AnamneseSubmission.id)
        .join(TaskAssignment, TaskAssignment.id == AnamneseSubmission.assignment_id)
        .where(
            TaskAssignment.student_id == user.id,
            TaskAssignment.patient_id == patient_id,
            AnamneseSubmission.submitted_at.is_not(None),
        )
        .limit(1)
    )
    return row.first() is not None


@router.get("/patients", response_model=None)
async def list_patients(
    eixo_a: Optional[EixoA] = Query(None),
    complexidade: Optional[ComplexidadeEnum] = Query(None),
    origem: Optional[Literal["gerado", "manual"]] = Query(None),
    active_only: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = select(VirtualPatient)
    if origem:
        q = q.where(VirtualPatient.origem == origem)
    if active_only:
        q = q.where(VirtualPatient.is_active == True)
    if eixo_a:
        q = q.where(or_(VirtualPatient.eixo_a == eixo_a, VirtualPatient.eixo_a_secundario == eixo_a))
    if complexidade:
        q = q.where(VirtualPatient.complexidade == complexidade)
    if not is_staff(user):
        # Aluno só vê os pacientes que tarefas atribuíram a ele.
        q = q.where(VirtualPatient.id.in_(select(TaskAssignment.patient_id).where(TaskAssignment.student_id == user.id)))
    q = q.order_by(VirtualPatient.case_number)
    result = await db.execute(q)
    patients = result.scalars().all()
    if is_staff(user):
        return [VirtualPatientResponse.model_validate(p) for p in patients]
    return [VirtualPatientStudentItem.model_validate(p) for p in patients]


@router.get("/patients/{patient_id}", response_model=None)
async def get_patient(
    patient_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(select(VirtualPatient).where(VirtualPatient.id == patient_id))
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not is_staff(user) and not await is_patient_assigned(db, user, patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    if is_staff(user) or await _student_finished_case(db, user, patient_id):
        return VirtualPatientDetail.from_patient(patient)
    base = VirtualPatientStudentItem.model_validate(patient).model_dump()
    case_data = {k: v for k, v in (patient.case_data or {}).items() if k in STUDENT_CASE_FIELDS}
    return VirtualPatientStudentDetail(**base, case_data=case_data)


@router.post("/patients", response_model=VirtualPatientResponse, status_code=status.HTTP_201_CREATED)
async def create_patient(
    data: VirtualPatientCreate,
    db: AsyncSession = Depends(get_db),
    staff: User = Depends(require_staff),
):
    existing = await db.execute(select(VirtualPatient).where(VirtualPatient.case_number == data.case_number))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Case number {data.case_number} already exists")
    patient = VirtualPatient(**data.model_dump(exclude={"case_data"}), case_data=data.case_data.model_dump(), origem="manual")
    db.add(patient)
    await db.commit()
    await db.refresh(patient)
    return patient


@router.delete("/patients/{patient_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_patient(
    patient_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Remove permanentemente o paciente e sessões/relatórios associados (admin)."""
    result = await db.execute(select(VirtualPatient).where(VirtualPatient.id == patient_id))
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    case_number = patient.case_number
    try:
        session_ids = select(SimulationSession.id).where(SimulationSession.patient_id == patient_id)
        await db.execute(delete(EvaluationReport).where(EvaluationReport.session_id.in_(session_ids)))
        await db.execute(delete(ConversationMessage).where(ConversationMessage.session_id.in_(session_ids)))
        await db.execute(delete(SimulationSession).where(SimulationSession.patient_id == patient_id))
        await db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.patient_id == patient_id))
        await db.execute(delete(VirtualPatient).where(VirtualPatient.id == patient_id))
        await db.commit()
    except Exception:
        await db.rollback()
        log.exception("Falha ao excluir paciente %s", patient_id)
        raise HTTPException(status_code=500, detail="Failed to delete patient")
    log.warning("Paciente %s (caso %s) excluído por %s", patient_id, case_number, admin.email)


@router.post("/search", response_model=list[KnowledgeSearchResult])
async def semantic_search(
    req: KnowledgeSearchRequest,
    db: AsyncSession = Depends(get_db),
    staff: User = Depends(require_staff),  # os trechos devolvidos são o gabarito do caso
):
    from app.core.embeddings import get_embedding

    query_embedding = await get_embedding(req.query)
    is_zero_vector = all(v == 0.0 for v in query_embedding)

    patient_filter = ""
    params: dict = {"top_k": req.top_k}
    if req.patient_id:
        patient_filter = "AND kc.patient_id = :patient_id"
        params["patient_id"] = str(req.patient_id)

    if is_zero_vector:
        # No API key — fall back to keyword search with ILIKE
        keyword = "%" + req.query.replace("%", "") + "%"
        params["keyword"] = keyword
        sql = text(f"""
            SELECT kc.patient_id, vp.nome AS patient_name, kc.section, kc.content,
                   0.5 AS similarity
            FROM knowledge_chunks kc
            JOIN virtual_patients vp ON vp.id = kc.patient_id
            WHERE kc.content ILIKE :keyword {patient_filter}
            ORDER BY kc.patient_id, kc.chunk_index
            LIMIT :top_k
        """)
    else:
        # Semantic search — CAST(:embedding AS vector) works with asyncpg
        embedding_str = "[" + ",".join(f"{v:.8f}" for v in query_embedding) + "]"
        params["embedding"] = embedding_str
        sql = text(f"""
            SELECT kc.patient_id, vp.nome AS patient_name, kc.section, kc.content,
                   1 - (kc.embedding <=> CAST(:embedding AS vector)) AS similarity
            FROM knowledge_chunks kc
            JOIN virtual_patients vp ON vp.id = kc.patient_id
            WHERE kc.embedding IS NOT NULL {patient_filter}
            ORDER BY kc.embedding <=> CAST(:embedding AS vector)
            LIMIT :top_k
        """)

    rows = await db.execute(sql, params)
    return [
        KnowledgeSearchResult(
            patient_id=row.patient_id, patient_name=row.patient_name,
            section=row.section, content=row.content, similarity=float(row.similarity),
        )
        for row in rows
    ]


@router.get("/stats")
async def knowledge_base_stats(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    patient_count = await db.scalar(select(func.count()).select_from(VirtualPatient))
    chunk_count = await db.scalar(select(func.count()).select_from(KnowledgeChunk))
    embedded_count = await db.scalar(
        select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.embedding.is_not(None))
    )
    by_area = await db.execute(
        select(VirtualPatient.eixo_a, func.count().label("count"))
        .group_by(VirtualPatient.eixo_a).order_by(VirtualPatient.eixo_a)
    )
    return {
        "total_patients": patient_count,
        "total_chunks": chunk_count,
        "embedded_chunks": embedded_count,
        "embedding_coverage": round(embedded_count / max(chunk_count, 1) * 100, 1),
        "by_clinical_area": {row.eixo_a: row.count for row in by_area},
    }


@router.post("/embed-all", tags=["knowledge_base"])
async def embed_all_chunks(
    batch_size: int = Query(default=20, le=100),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """
    Generates OpenAI embeddings for all knowledge_chunks with embedding IS NULL.
    Call once after populating the database. Returns a progress summary.
    """
    from app.core.embeddings import get_embeddings_batch

    # Fetch all chunks without embeddings
    result = await db.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.content)
        .where(KnowledgeChunk.embedding.is_(None))
        .order_by(KnowledgeChunk.id)
    )
    rows = result.all()

    if not rows:
        return {"message": "All chunks already have embeddings.", "updated": 0}

    total = len(rows)
    updated = 0
    errors = 0

    for i in range(0, total, batch_size):
        batch = rows[i : i + batch_size]
        ids = [r.id for r in batch]
        texts = [r.content for r in batch]

        try:
            embeddings = await get_embeddings_batch(texts)
        except Exception as e:
            errors += len(batch)
            continue

        for chunk_id, emb in zip(ids, embeddings):
            vec_str = "[" + ",".join(f"{v:.8f}" for v in emb) + "]"
            await db.execute(
                text(
                    "UPDATE knowledge_chunks SET embedding = CAST(:emb AS vector) WHERE id = :id"
                ),
                {"emb": vec_str, "id": str(chunk_id)},
            )
        await db.commit()
        updated += len(batch)

    return {
        "message": "Done",
        "total_without_embedding": total,
        "updated": updated,
        "errors": errors,
    }


@router.post("/ingest", status_code=status.HTTP_202_ACCEPTED)
async def trigger_ingestion(
    cases_dir: str = "/app/data/cases", reset: bool = False, admin: User = Depends(require_admin)
):
    from app.core.tasks import ingest_cases_task
    task = ingest_cases_task.delay(cases_dir=cases_dir, reset=reset)
    return {"task_id": task.id, "status": "queued"}


@router.post("/ingest-sync", status_code=status.HTTP_200_OK, tags=["knowledge_base"])
async def ingest_sync(
    cases_dir: str = Query(default="/app/data/cases"),
    reset: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """
    Runs case ingestion synchronously (no Celery/Redis required).
    Reads Caso_*.docx, parses with pandoc, upserts patients + chunks + embeddings.
    Use reset=true to wipe and rebuild from scratch.
    """
    import sys
    from pathlib import Path
    sys.path.insert(0, "/app")
    from scripts.ingest.ingest_cases import ingest_case, OPENAI_API_KEY

    cases_path = Path(cases_dir)
    docx_files = sorted(cases_path.glob("Caso_*.docx"))
    if not docx_files:
        raise HTTPException(status_code=404, detail=f"No Caso_*.docx files found in {cases_dir}")

    if reset:
        await db.execute(text("DELETE FROM knowledge_chunks"))
        await db.execute(text("DELETE FROM virtual_patients"))
        await db.commit()

    success, errors = 0, []
    for docx_path in docx_files:
        try:
            await ingest_case(docx_path, db, OPENAI_API_KEY)
            success += 1
        except Exception as exc:
            errors.append({"file": docx_path.name, "error": str(exc)})

    return {
        "processed": success,
        "errors": errors,
        "cases_dir": cases_dir,
        "reset": reset,
    }
