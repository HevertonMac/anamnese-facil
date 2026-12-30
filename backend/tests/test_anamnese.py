"""Anamnese do aluno: rascunho, submissão (conversa prévia, prazo, tarefa aberta) e leitura pelo professor."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.main import app
from app.modules.anamnese import router as an_router
from app.modules.anamnese import service
from app.modules.auth.router import get_current_user

pytestmark = pytest.mark.asyncio
NOW = datetime.now(timezone.utc)


def _as(role="student"):
    u = MagicMock()
    u.id = uuid.uuid4()
    u.role = role
    app.dependency_overrides[get_current_user] = lambda: u
    return u


def _task(status="open", due=None):
    t = MagicMock()
    t.id, t.class_id, t.status, t.due_at = uuid.uuid4(), uuid.uuid4(), status, due
    t.title, t.instructions = "T", None
    return t


def _assignment(student_id):
    a = MagicMock()
    a.id, a.student_id, a.patient_id, a.task_id = uuid.uuid4(), student_id, uuid.uuid4(), uuid.uuid4()
    return a


def _db_get(db, a, t):
    async def get(model, _id):
        return a if model.__name__ == "TaskAssignment" else t
    db.get = AsyncMock(side_effect=get)


def _res(one=None, rows=None):
    r = MagicMock()
    r.scalar_one_or_none.return_value = one
    r.all.return_value = rows or []
    r.scalar.return_value = 0
    return r


CAMPOS = {k: f"texto {k}" for k in service.FIELD_KEYS}


# ── campos ───────────────────────────────────────────────

def test_campos_pedidos():
    assert service.FIELD_KEYS == [
        "identificacao", "queixa_principal", "historia_doenca_atual", "antecedentes_pessoais",
        "antecedentes_familiares", "habitos_condicoes_vida", "revisao_sistemas",
    ]


def test_campo_desconhecido_e_rejeitado():
    with pytest.raises(HTTPException) as e:
        service.clean_fields({"gabarito": "x"})
    assert e.value.status_code == 422


def test_campos_ausentes_viram_vazio():
    out = service.clean_fields({"queixa_principal": "dor"})
    assert out["queixa_principal"] == "dor" and out["identificacao"] == "" and set(out) == set(service.FIELD_KEYS)


def test_campo_grande_demais_e_rejeitado():
    with pytest.raises(HTTPException):
        service.clean_fields({"queixa_principal": "x" * (service.MAX_FIELD_CHARS + 1)})


# ── rascunho ─────────────────────────────────────────────

async def test_salva_rascunho(api_client, mock_db_session, monkeypatch):
    aluno = _as()
    a, t = _assignment(aluno.id), _task()
    _db_get(mock_db_session, a, t)
    mock_db_session.execute = AsyncMock(return_value=_res(one=None))
    r = await api_client.put(f"/api/v1/anamnese/assignments/{a.id}/draft", json={"fields": {"queixa_principal": "dor"}})
    assert r.status_code == 200, r.text
    sub = mock_db_session.add.call_args.args[0]
    assert sub.draft["queixa_principal"] == "dor" and sub.submitted_at is None
    assert r.json()["submitted_at"] is None


async def test_rascunho_de_outro_aluno_da_404(api_client, mock_db_session):
    _as()
    a, t = _assignment(uuid.uuid4()), _task()
    _db_get(mock_db_session, a, t)
    r = await api_client.put(f"/api/v1/anamnese/assignments/{a.id}/draft", json={"fields": {}})
    assert r.status_code == 404
    mock_db_session.add.assert_not_called()


async def test_workspace_de_outro_aluno_da_404(api_client, mock_db_session):
    _as()
    a, t = _assignment(uuid.uuid4()), _task()
    _db_get(mock_db_session, a, t)
    assert (await api_client.get(f"/api/v1/anamnese/assignments/{a.id}")).status_code == 404


@pytest.mark.parametrize("task", [_task(status="closed"), _task(due=NOW - timedelta(hours=1))])
async def test_rascunho_bloqueado_com_tarefa_encerrada_ou_prazo_vencido(api_client, mock_db_session, task):
    aluno = _as()
    a = _assignment(aluno.id)
    _db_get(mock_db_session, a, task)
    r = await api_client.put(f"/api/v1/anamnese/assignments/{a.id}/draft", json={"fields": {"queixa_principal": "x"}})
    assert r.status_code == 409


# ── submissão ────────────────────────────────────────────

async def test_nao_submete_sem_ter_conversado(api_client, mock_db_session, monkeypatch):
    aluno = _as()
    a, t = _assignment(aluno.id), _task()
    _db_get(mock_db_session, a, t)
    monkeypatch.setattr(service, "has_interviewed", AsyncMock(return_value=False))
    r = await api_client.post(f"/api/v1/anamnese/assignments/{a.id}/submit", json={"fields": CAMPOS})
    assert r.status_code == 409 and "Converse" in r.json()["detail"]
    mock_db_session.add.assert_not_called()


async def test_submete_com_data_e_hora(api_client, mock_db_session, monkeypatch):
    aluno = _as()
    a, t = _assignment(aluno.id), _task(due=NOW + timedelta(days=1))
    _db_get(mock_db_session, a, t)
    monkeypatch.setattr(service, "has_interviewed", AsyncMock(return_value=True))
    mock_db_session.execute = AsyncMock(return_value=_res(one=None))
    r = await api_client.post(f"/api/v1/anamnese/assignments/{a.id}/submit", json={"fields": CAMPOS})
    assert r.status_code == 200, r.text
    sub = mock_db_session.add.call_args.args[0]
    assert sub.submitted_at is not None and sub.content == CAMPOS and sub.draft == CAMPOS
    assert r.json()["submitted_at"]


async def test_reenvio_atualiza_a_mesma_submissao(api_client, mock_db_session, monkeypatch):
    aluno = _as()
    a, t = _assignment(aluno.id), _task()
    _db_get(mock_db_session, a, t)
    monkeypatch.setattr(service, "has_interviewed", AsyncMock(return_value=True))
    existente = MagicMock(draft={}, content={"queixa_principal": "antiga"}, submitted_at=NOW - timedelta(days=1))
    mock_db_session.execute = AsyncMock(return_value=_res(one=existente))
    r = await api_client.post(f"/api/v1/anamnese/assignments/{a.id}/submit", json={"fields": CAMPOS})
    assert r.status_code == 200
    mock_db_session.add.assert_not_called()  # não cria segunda submissão
    assert existente.content == CAMPOS and existente.submitted_at > NOW - timedelta(minutes=1)


async def test_submissao_vazia_e_recusada(api_client, mock_db_session, monkeypatch):
    aluno = _as()
    a, t = _assignment(aluno.id), _task()
    _db_get(mock_db_session, a, t)
    monkeypatch.setattr(service, "has_interviewed", AsyncMock(return_value=True))
    r = await api_client.post(f"/api/v1/anamnese/assignments/{a.id}/submit", json={"fields": {}})
    assert r.status_code == 422


@pytest.mark.parametrize("task", [_task(status="closed"), _task(due=NOW - timedelta(minutes=1))])
async def test_nao_submete_apos_prazo_ou_com_tarefa_encerrada(api_client, mock_db_session, monkeypatch, task):
    aluno = _as()
    a = _assignment(aluno.id)
    _db_get(mock_db_session, a, task)
    monkeypatch.setattr(service, "has_interviewed", AsyncMock(return_value=True))
    r = await api_client.post(f"/api/v1/anamnese/assignments/{a.id}/submit", json={"fields": CAMPOS})
    assert r.status_code == 409
    mock_db_session.add.assert_not_called()


async def test_submete_o_rascunho_salvo_quando_nao_envia_campos(api_client, mock_db_session, monkeypatch):
    aluno = _as()
    a, t = _assignment(aluno.id), _task()
    _db_get(mock_db_session, a, t)
    monkeypatch.setattr(service, "has_interviewed", AsyncMock(return_value=True))
    existente = MagicMock(draft={"queixa_principal": "dor"}, content=None, submitted_at=None)
    mock_db_session.execute = AsyncMock(return_value=_res(one=existente))
    r = await api_client.post(f"/api/v1/anamnese/assignments/{a.id}/submit", json={})
    assert r.status_code == 200
    assert existente.content["queixa_principal"] == "dor"


async def test_has_interviewed_conta_falas_do_aluno(mock_db_session):
    r = MagicMock()
    r.scalar.return_value = 3
    mock_db_session.execute = AsyncMock(return_value=r)
    assert await service.has_interviewed(mock_db_session, uuid.uuid4()) is True
    r.scalar.return_value = 0
    assert await service.has_interviewed(mock_db_session, uuid.uuid4()) is False


# ── professor ────────────────────────────────────────────

def _review_setup(monkeypatch, mock_db_session, *, pode, sub):
    a, t = _assignment(uuid.uuid4()), _task()
    aluno = MagicMock(full_name="Ana")
    paciente = MagicMock(id=a.patient_id, case_number=4, nome="Maria", idade=50)

    async def get(model, _id):
        return {"TaskAssignment": a, "ClassTask": t, "User": aluno, "VirtualPatient": paciente}[model.__name__]
    mock_db_session.get = AsyncMock(side_effect=get)
    monkeypatch.setattr(service, "can_manage_class", AsyncMock(return_value=pode))
    monkeypatch.setattr(service, "get_submission", AsyncMock(return_value=sub))
    monkeypatch.setattr(an_router, "_conversation", AsyncMock(return_value=[]))
    return a


async def test_professor_le_so_o_conteudo_submetido(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    sub = MagicMock(draft={"queixa_principal": "RASCUNHO"}, content={"queixa_principal": "ENVIADO"}, submitted_at=NOW)
    a = _review_setup(monkeypatch, mock_db_session, pode=True, sub=sub)
    r = await api_client.get(f"/api/v1/anamnese/assignments/{a.id}/review")
    assert r.status_code == 200, r.text
    assert r.json()["content"]["queixa_principal"] == "ENVIADO"
    assert "RASCUNHO" not in r.text and "system_prompt" not in r.text


async def test_professor_nao_ve_rascunho_nao_submetido(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    sub = MagicMock(draft={"queixa_principal": "SEGREDO"}, content=None, submitted_at=None)
    a = _review_setup(monkeypatch, mock_db_session, pode=True, sub=sub)
    r = await api_client.get(f"/api/v1/anamnese/assignments/{a.id}/review")
    assert r.status_code == 200 and r.json()["content"] is None and r.json()["submitted_at"] is None
    assert "SEGREDO" not in r.text


async def test_professor_de_outra_turma_nao_le(api_client, mock_db_session, monkeypatch):
    _as("teacher")
    a = _review_setup(monkeypatch, mock_db_session, pode=False, sub=None)
    assert (await api_client.get(f"/api/v1/anamnese/assignments/{a.id}/review")).status_code == 403


async def test_aluno_nao_usa_a_revisao(api_client, mock_db_session, monkeypatch):
    _as("student")
    assert (await api_client.get(f"/api/v1/anamnese/assignments/{uuid.uuid4()}/review")).status_code == 403


async def test_conversa_nao_seleciona_system_prompt(mock_db_session):
    """A consulta lista colunas explícitas: o system_prompt (gabarito) nunca é carregado."""
    mock_db_session.execute = AsyncMock(return_value=_res())
    await an_router._conversation(mock_db_session, uuid.uuid4())
    sql = str(mock_db_session.execute.call_args.args[0])
    assert "system_prompt" not in sql
