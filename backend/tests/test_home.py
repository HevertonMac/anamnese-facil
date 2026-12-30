"""Tela inicial do docente: escopo, pendências, leitura de conversas pelo responsável da turma."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.db.models import SimulationSession
from app.main import app
from app.modules.auth.router import get_current_user
from app.modules.chat import service as chat_service
from app.modules.home import service as home

pytestmark = pytest.mark.asyncio

NOW = datetime.now(timezone.utc)


def _as(role):
    actor = MagicMock()
    actor.id, actor.role = uuid.uuid4(), role
    app.dependency_overrides[get_current_user] = lambda: actor
    return actor


def _res(rows=(), scalar=None):
    r = MagicMock()
    r.all.return_value = list(rows)
    r.scalars.return_value.all.return_value = list(rows)
    r.scalar_one_or_none.return_value = scalar
    return r


def _task(class_id, title, due):
    t = MagicMock()
    t.id, t.class_id, t.title, t.due_at = uuid.uuid4(), class_id, title, due
    return t


# ── escopo ───────────────────────────────────────────────

def _sql(user):
    return str(home.scoped_classes_stmt(user).compile(dialect=postgresql.dialect()))


@pytest.mark.parametrize("role,filtra", [("teacher", True), ("coordinator", False), ("admin", False)])
async def test_escopo_das_turmas_por_papel(role, filtra):
    user = MagicMock(role=role, id=uuid.uuid4())
    assert ("class_teachers" in _sql(user)) is filtra


async def test_aluno_nao_acessa_a_tela_do_docente(api_client):
    _as("student")
    assert (await api_client.get("/api/v1/home/teacher")).status_code == 403


async def test_professor_sem_turma_recebe_estado_vazio(api_client, mock_db_session):
    _as("teacher")
    mock_db_session.execute = AsyncMock(return_value=_res())
    mock_db_session.scalar = AsyncMock()
    r = await api_client.get("/api/v1/home/teacher")
    assert r.status_code == 200
    body = r.json()
    assert body["has_classes"] is False and body["tasks"] == [] and body["recent"] == []
    assert body["pending"]["enrollments"]["count"] == 0
    assert body["system"] is None
    mock_db_session.scalar.assert_not_called()


# ── agregado ─────────────────────────────────────────────

def _cenario(mock_db_session, monkeypatch):
    """Uma turma, 4 alunos aprovados (A..D) e três tarefas abertas:
       T1 vence em 2 dias: A não iniciou, B conversando, C concluiu, D sem paciente.
       T2 sem prazo: todos atribuídos.  T3 venceu ontem: A não iniciou."""
    cid = uuid.uuid4()
    a, b, c, d = (uuid.uuid4() for _ in range(4))
    t1 = _task(cid, "T1", NOW + timedelta(days=2))
    t2 = _task(cid, "T2", None)
    t3 = _task(cid, "T3", NOW - timedelta(days=1))
    ass = {n: uuid.uuid4() for n in ("a1", "b1", "c1", "a3")}
    alunos = [(cid, a, "Ana"), (cid, b, "Bia"), (cid, c, "Caio"), (cid, d, "Davi")]
    assignments = [
        (ass["a1"], t1.id, a, "Ana"), (ass["b1"], t1.id, b, "Bia"), (ass["c1"], t1.id, c, "Caio"),
        *[(uuid.uuid4(), t2.id, s, n) for _, s, n in alunos],
        (ass["a3"], t3.id, a, "Ana"),
        *[(uuid.uuid4(), t3.id, s, n) for _, s, n in alunos[1:]],
    ]
    sess = (uuid.uuid4(), "ended", NOW, "Caio", "Maria", 3, "T1", cid)
    mock_db_session.execute = AsyncMock(side_effect=[
        _res([(cid, "Anamnese", "2026.3")]),                                   # turmas do escopo
        _res([(uuid.uuid4(), cid, uuid.uuid4(), "Eva"), (uuid.uuid4(), cid, uuid.uuid4(), "Fábio")]),  # matrículas pendentes
        _res([t1, t2, t3]),                                                    # tarefas abertas
        _res(assignments),
        _res(alunos),                                                          # alunos aprovados
        _res([sess]),                                                          # conversas recentes
        _res([(sess[0], 7)]),                                                  # perguntas
    ])
    monkeypatch.setattr(home, "_session_stats", AsyncMock(return_value={
        ass["b1"]: (2, 0), ass["c1"]: (1, 1),
    }))
    # "concluída" = anamnese submetida: só Caio submeteu em T1
    monkeypatch.setattr(home, "submitted_assignment_ids", AsyncMock(return_value={ass["c1"]}))
    return t1, t3


async def test_contagens_das_pendencias(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    t1, t3 = _cenario(mock_db_session, monkeypatch)
    r = await api_client.get("/api/v1/home/teacher")
    assert r.status_code == 200, r.text
    p = r.json()["pending"]
    assert p["enrollments"]["count"] == 2
    # só A, em T1: T3 já venceu (não é "vence em até 3 dias") e T2 não tem prazo
    assert [(i["student_name"], i["task_title"]) for i in p["not_started"]["items"]] == [("Ana", "T1")]
    assert p["not_started"]["count"] == 1
    # só Davi, em T1
    assert [(i["student_name"], i["task_title"]) for i in p["unassigned"]["items"]] == [("Davi", "T1")]
    assert p["unassigned"]["count"] == 1


async def test_tarefas_em_andamento_com_progresso_e_atraso(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    _cenario(mock_db_session, monkeypatch)
    body = (await api_client.get("/api/v1/home/teacher")).json()
    por_titulo = {t["title"]: t for t in body["tasks"]}
    assert (por_titulo["T1"]["done_count"], por_titulo["T1"]["total"], por_titulo["T1"]["overdue"]) == (1, 3, False)
    assert por_titulo["T2"]["due_at"] is None and por_titulo["T2"]["done_count"] == 0
    assert por_titulo["T3"]["overdue"] is True
    assert por_titulo["T1"]["class_title"] == "2026.3 - Anamnese"


async def test_conversas_recentes_trazem_perguntas_e_situacao(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    _cenario(mock_db_session, monkeypatch)
    [c] = (await api_client.get("/api/v1/home/teacher")).json()["recent"]
    assert (c["student_name"], c["patient_name"], c["questions"], c["state"]) == ("Caio", "Maria", 7, "done")
    assert "system_prompt" not in c


async def test_numero_fixo_de_consultas(api_client, mock_db_session, monkeypatch):
    _as("coordinator")
    _cenario(mock_db_session, monkeypatch)
    await api_client.get("/api/v1/home/teacher")
    assert mock_db_session.execute.await_count == 7  # não cresce com turmas, tarefas ou alunos


async def test_so_admin_recebe_metricas_tecnicas(api_client, mock_db_session, monkeypatch):
    _as("admin")
    mock_db_session.execute = AsyncMock(return_value=_res())
    mock_db_session.scalar = AsyncMock(side_effect=[200, 150])
    body = (await api_client.get("/api/v1/home/teacher")).json()
    assert body["system"] == {"total_chunks": 200, "embedding_coverage": 75.0}

    _as("coordinator")
    mock_db_session.scalar = AsyncMock()
    assert (await api_client.get("/api/v1/home/teacher")).json()["system"] is None


# ── leitura de conversas ─────────────────────────────────

def _sessao(com_tarefa=True):
    s = SimulationSession(
        id=uuid.uuid4(), patient_id=uuid.uuid4(), student_id=uuid.uuid4(), status="active", started_at=NOW,
        provider="openai", model="gpt-x", temperature=0.7, system_prompt="GABARITO SECRETO",
        assignment_id=uuid.uuid4() if com_tarefa else None,
    )
    s.messages = []
    return s


def _db_sessao(mock_db_session, sessao, class_id):
    mock_db_session.execute = AsyncMock(side_effect=[_res(scalar=sessao), _res(scalar=class_id)] * 4)


async def test_responsavel_le_a_conversa_sem_system_prompt(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    sessao = _sessao()
    _db_sessao(mock_db_session, sessao, uuid.uuid4())
    monkeypatch.setattr(chat_service, "can_manage_class", AsyncMock(return_value=True))
    r = await api_client.get(f"/api/v1/chat/sessions/{sessao.id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["system_prompt"] is None
    assert "GABARITO" not in r.text
    assert (body["provider"], body["model"], body["temperature"]) == (None, None, None)


async def test_professor_de_outra_turma_nao_le(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    sessao = _sessao()
    _db_sessao(mock_db_session, sessao, uuid.uuid4())
    monkeypatch.setattr(chat_service, "can_manage_class", AsyncMock(return_value=False))
    assert (await api_client.get(f"/api/v1/chat/sessions/{sessao.id}")).status_code == 403


async def test_conversa_sem_tarefa_continua_restrita_ao_dono(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    sessao = _sessao(com_tarefa=False)
    _db_sessao(mock_db_session, sessao, None)
    monkeypatch.setattr(chat_service, "can_manage_class", AsyncMock(return_value=True))
    assert (await api_client.get(f"/api/v1/chat/sessions/{sessao.id}")).status_code == 403


async def test_aluno_nao_le_conversa_de_colega(api_client, mock_db_session, monkeypatch):
    _as("student")
    sessao = _sessao()
    _db_sessao(mock_db_session, sessao, uuid.uuid4())
    monkeypatch.setattr(chat_service, "can_manage_class", AsyncMock(return_value=True))
    assert (await api_client.get(f"/api/v1/chat/sessions/{sessao.id}")).status_code == 403


@pytest.mark.parametrize("metodo,rota,corpo", [
    ("post", "messages", {"content": "Bom dia"}),
    ("post", "end", None),
    ("post", "acompanhante", {"presente": False}),
])
async def test_responsavel_nao_escreve_na_conversa_do_aluno(api_client, mock_db_session, monkeypatch, metodo, rota, corpo):
    _as("teacher")
    sessao = _sessao()
    _db_sessao(mock_db_session, sessao, uuid.uuid4())
    monkeypatch.setattr(chat_service, "can_manage_class", AsyncMock(return_value=True))
    r = await getattr(api_client, metodo)(f"/api/v1/chat/sessions/{sessao.id}/{rota}", json=corpo)
    assert r.status_code == 403
    assert sessao.status == "active"
    mock_db_session.commit.assert_not_called()


async def test_admin_continua_vendo_o_system_prompt(api_client, mock_db_session):
    _as("admin")
    sessao = _sessao()
    mock_db_session.execute = AsyncMock(return_value=_res(scalar=sessao))
    r = await api_client.get(f"/api/v1/chat/sessions/{sessao.id}")
    assert r.status_code == 200 and r.json()["system_prompt"] == "GABARITO SECRETO"
