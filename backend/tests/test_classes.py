"""Turmas (período - disciplina): criação pela equipe, matrícula do aluno e decisão dos professores."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.main import app
from app.modules.auth.router import get_current_user
from app.modules.classes import router as classes_router
from app.modules.classes import service as classes_service

pytestmark = pytest.mark.asyncio


def _as(role):
    actor = MagicMock()
    actor.id = uuid.uuid4()
    actor.role = role
    app.dependency_overrides[get_current_user] = lambda: actor
    return actor


def _turma(status="open", period="2026.3", name="Anamnese em cavalos"):
    c = MagicMock()
    c.id, c.status, c.period, c.name = uuid.uuid4(), status, period, name
    return c


def _sem_dados(db, scalars=()):
    r = MagicMock()
    r.all.return_value = []
    r.scalars.return_value.all.return_value = list(scalars)
    r.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(return_value=r)


async def test_titulo_junta_periodo_e_disciplina():
    assert classes_router._title(_turma()) == "2026.3 - Anamnese em cavalos"


@pytest.mark.parametrize("role", ["admin", "coordinator", "teacher"])
async def test_equipe_cria_turma(api_client, mock_db_session, role):
    ator = _as(role)
    _sem_dados(mock_db_session, scalars=[ator.id])  # consulta que valida os responsáveis
    r = await api_client.post("/api/v1/classes", json={"name": "Anamnese em cavalos", "period": "2026.3"})
    assert r.status_code == 201, r.text
    criada = mock_db_session.add.call_args_list[0].args[0]
    assert criada.created_by == ator.id and criada.status == "open"
    if role == "teacher":  # professor que cria vira responsável
        vinculos = [c.args[0] for c in mock_db_session.add.call_args_list if hasattr(c.args[0], "teacher_id")]
        assert [v.teacher_id for v in vinculos] == [ator.id]


async def test_aluno_nao_cria_turma(api_client):
    _as("student")
    r = await api_client.post("/api/v1/classes", json={"name": "X", "period": "2026.1"})
    assert r.status_code == 403


async def test_periodo_e_obrigatorio(api_client):
    _as("admin")
    assert (await api_client.post("/api/v1/classes", json={"name": "X"})).status_code == 422


async def test_aluno_pede_matricula(api_client, mock_db_session, monkeypatch):
    aluno = _as("student")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    _sem_dados(mock_db_session)
    r = await api_client.post(f"/api/v1/classes/{turma.id}/enroll")
    assert r.status_code == 200, r.text
    pedido = mock_db_session.add.call_args_list[0].args[0]
    assert (pedido.student_id, pedido.status) == (aluno.id, "pending")


async def test_nao_pede_matricula_em_turma_fechada(api_client, mock_db_session, monkeypatch):
    _as("student")
    turma = _turma(status="closed")
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    assert (await api_client.post(f"/api/v1/classes/{turma.id}/enroll")).status_code == 409


async def test_nao_duplica_pedido(api_client, mock_db_session, monkeypatch):
    _as("student")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    existente = MagicMock(status="pending")
    r = MagicMock()
    r.scalar_one_or_none.return_value = existente
    mock_db_session.execute = AsyncMock(return_value=r)
    assert (await api_client.post(f"/api/v1/classes/{turma.id}/enroll")).status_code == 409


async def test_pedido_recusado_pode_ser_refeito(api_client, mock_db_session, monkeypatch):
    _as("student")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    existente = MagicMock(status="rejected")
    r = MagicMock()
    r.scalar_one_or_none.return_value = existente
    r.all.return_value = []
    r.scalars.return_value.all.return_value = []
    mock_db_session.execute = AsyncMock(return_value=r)
    assert (await api_client.post(f"/api/v1/classes/{turma.id}/enroll")).status_code == 200
    assert existente.status == "pending"


async def test_equipe_nao_pede_matricula(api_client):
    _as("teacher")
    assert (await api_client.post(f"/api/v1/classes/{uuid.uuid4()}/enroll")).status_code == 403


@pytest.mark.parametrize("acao,esperado", [("approve", "approved"), ("reject", "rejected")])
async def test_responsavel_decide_matricula(api_client, mock_db_session, monkeypatch, acao, esperado):
    prof = _as("teacher")
    pedido = MagicMock(status="pending", class_id=uuid.uuid4(), student_id=uuid.uuid4(), created_at=None)
    pedido.id = uuid.uuid4()
    mock_db_session.get = AsyncMock(side_effect=[pedido, MagicMock(full_name="Ana", email="a@x.com")])
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=True))
    atribui = AsyncMock(return_value=0)
    monkeypatch.setattr(classes_router.task_service, "assign_new_student", atribui)
    r = await api_client.post(f"/api/v1/classes/enrollments/{pedido.id}/{acao}")
    assert r.status_code == 200, r.text
    assert (pedido.status, pedido.decided_by) == (esperado, prof.id)
    # só quem foi aprovado recebe as tarefas aleatórias que já existiam
    assert atribui.await_count == (1 if acao == "approve" else 0)


async def test_professor_de_outra_turma_nao_decide(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    pedido = MagicMock(status="pending", class_id=uuid.uuid4())
    mock_db_session.get = AsyncMock(return_value=pedido)
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=False))
    r = await api_client.post(f"/api/v1/classes/enrollments/{uuid.uuid4()}/approve")
    assert r.status_code == 403 and pedido.status == "pending"


async def test_aluno_nao_decide_matricula(api_client):
    _as("student")
    assert (await api_client.post(f"/api/v1/classes/enrollments/{uuid.uuid4()}/approve")).status_code == 403


@pytest.mark.parametrize("role,vinculado,esperado", [
    ("admin", False, True), ("coordinator", False, True),
    ("teacher", True, True), ("teacher", False, False), ("student", True, False),
])
async def test_quem_gere_a_turma(mock_db_session, role, vinculado, esperado):
    user = MagicMock(id=uuid.uuid4(), role=role)
    r = MagicMock()
    r.first.return_value = (1,) if vinculado else None
    mock_db_session.execute = AsyncMock(return_value=r)
    assert await classes_service.can_manage_class(mock_db_session, user, uuid.uuid4()) is esperado


async def test_fechar_turma_exige_gestao(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=False))
    r = await api_client.patch(f"/api/v1/classes/{turma.id}", json={"status": "closed"})
    assert r.status_code == 403 and turma.status == "open"


# ── cancelar matrícula, editar e excluir turma ────────────

async def test_aluno_cancela_pedido_pendente(api_client, mock_db_session):
    aluno = _as("student")
    pedido = MagicMock(status="pending", student_id=aluno.id)
    mock_db_session.get = AsyncMock(return_value=pedido)
    r = await api_client.delete(f"/api/v1/classes/enrollments/{uuid.uuid4()}")
    assert r.status_code == 204
    mock_db_session.delete.assert_awaited_once_with(pedido)


@pytest.mark.parametrize("st", ["approved", "rejected"])
async def test_nao_cancela_pedido_ja_decidido(api_client, mock_db_session, st):
    aluno = _as("student")
    mock_db_session.get = AsyncMock(return_value=MagicMock(status=st, student_id=aluno.id))
    r = await api_client.delete(f"/api/v1/classes/enrollments/{uuid.uuid4()}")
    assert r.status_code == 409
    mock_db_session.delete.assert_not_awaited()


async def test_aluno_nao_cancela_pedido_de_colega(api_client, mock_db_session):
    _as("student")
    mock_db_session.get = AsyncMock(return_value=MagicMock(status="pending", student_id=uuid.uuid4()))
    r = await api_client.delete(f"/api/v1/classes/enrollments/{uuid.uuid4()}")
    assert r.status_code == 404
    mock_db_session.delete.assert_not_awaited()


async def test_editar_turma_nome_periodo_responsaveis(api_client, mock_db_session, monkeypatch):
    _as("admin")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=True))
    _sem_dados(mock_db_session)
    r = await api_client.patch(f"/api/v1/classes/{turma.id}", json={"name": " Nova ", "period": "2027.1", "teacher_ids": []})
    assert r.status_code == 200, r.text
    assert (turma.name, turma.period) == ("Nova", "2027.1")


async def test_exclui_turma_sem_historico(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=True))
    monkeypatch.setattr(classes_service, "class_has_history", AsyncMock(return_value=False))
    r = await api_client.delete(f"/api/v1/classes/{turma.id}")
    assert r.status_code == 204
    mock_db_session.delete.assert_awaited_once_with(turma)


async def test_turma_com_historico_nao_e_excluida(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=True))
    monkeypatch.setattr(classes_service, "class_has_history", AsyncMock(return_value=True))
    r = await api_client.delete(f"/api/v1/classes/{turma.id}")
    assert r.status_code == 409 and "Encerre a turma" in r.json()["detail"]
    mock_db_session.delete.assert_not_awaited()


async def test_professor_de_outra_turma_nao_exclui(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=False))
    assert (await api_client.delete(f"/api/v1/classes/{turma.id}")).status_code == 403
    mock_db_session.delete.assert_not_awaited()


async def test_aluno_nao_exclui_turma(api_client):
    _as("student")
    assert (await api_client.delete(f"/api/v1/classes/{uuid.uuid4()}")).status_code == 403


async def test_historico_da_turma_consulta_sessoes_das_tarefas(mock_db_session):
    r = MagicMock()
    r.first.return_value = (1,)
    mock_db_session.execute = AsyncMock(return_value=r)
    assert await classes_service.class_has_history(mock_db_session, uuid.uuid4()) is True
    r.first.return_value = None
    assert await classes_service.class_has_history(mock_db_session, uuid.uuid4()) is False


# ── ambiente da turma (/classes/{id}/overview) ─────────────

def _info(turma):
    return classes_router.ClassOut(
        id=str(turma.id), title="2026.3 - X", name=turma.name, period=turma.period, status="open",
        pending_count=3, approved_count=9,
    )


def _preparar_overview(monkeypatch, mock_db_session, matricula, pode_gerir=False):
    turma = _turma()
    monkeypatch.setattr(classes_router, "_get_class", AsyncMock(return_value=turma))
    monkeypatch.setattr(classes_router, "_build_out", AsyncMock(return_value=[_info(turma)]))
    minhas = AsyncMock(return_value=[])
    monkeypatch.setattr(classes_router, "my_assignments", minhas)
    monkeypatch.setattr(classes_router, "_task_outs", AsyncMock(return_value=[]))
    monkeypatch.setattr(classes_service, "can_manage_class", AsyncMock(return_value=pode_gerir))
    r = MagicMock()
    r.scalar_one_or_none.return_value = matricula
    r.all.return_value = []
    r.scalars.return_value.all.return_value = []
    mock_db_session.execute = AsyncMock(return_value=r)
    return turma, minhas


async def test_aluno_aprovado_ve_so_o_proprio(api_client, mock_db_session, monkeypatch):
    aluno = _as("student")
    turma, minhas = _preparar_overview(monkeypatch, mock_db_session, "approved")
    r = await api_client.get(f"/api/v1/classes/{turma.id}/overview")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["view"] == "student"
    assert body["enrollments"] == [] and body["tasks"] == []  # nada de colegas nem visão da equipe
    assert body["info"]["pending_count"] == 0 and body["info"]["approved_count"] == 0
    minhas.assert_awaited_once()
    assert minhas.await_args.args[1] is aluno and minhas.await_args.args[2] == turma.id


@pytest.mark.parametrize("matricula", [None, "pending", "rejected"])
async def test_aluno_nao_aprovado_nao_entra(api_client, mock_db_session, monkeypatch, matricula):
    _as("student")
    turma, minhas = _preparar_overview(monkeypatch, mock_db_session, matricula)
    assert (await api_client.get(f"/api/v1/classes/{turma.id}/overview")).status_code == 403
    minhas.assert_not_awaited()


async def test_responsavel_ve_a_turma_inteira(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    turma, _ = _preparar_overview(monkeypatch, mock_db_session, None, pode_gerir=True)
    r = await api_client.get(f"/api/v1/classes/{turma.id}/overview")
    assert r.status_code == 200 and r.json()["view"] == "staff"
    assert r.json()["info"]["approved_count"] == 9


async def test_professor_de_outra_turma_nao_ve(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    turma, _ = _preparar_overview(monkeypatch, mock_db_session, None, pode_gerir=False)
    assert (await api_client.get(f"/api/v1/classes/{turma.id}/overview")).status_code == 403
