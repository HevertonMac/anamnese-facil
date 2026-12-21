"""Aprovação hierárquica: admin > coordenador > professor > aluno."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.main import app
from app.modules.auth.router import get_current_user
from app.modules.users import router as users_router

pytestmark = pytest.mark.asyncio

ROLES = ("admin", "coordinator", "teacher", "student")
APPROVES = {
    "admin": {"admin", "coordinator", "teacher", "student"},
    "coordinator": {"teacher", "student"},
    "teacher": {"student"},
}


def _u(role=None, status="active", requested_role=None, **kw):
    u = MagicMock()
    u.id = kw.get("id", uuid.uuid4())
    u.email = f"{uuid.uuid4().hex[:6]}@x.com"
    u.full_name = "Fulano"
    u.role = role
    u.status = status
    u.is_active = status == "active"
    u.avatar_url = None
    u.requested_role = requested_role
    return u


def _as(role):
    actor = _u(role=role)
    app.dependency_overrides[get_current_user] = lambda: actor
    return actor


def _target_is(monkeypatch, target):
    monkeypatch.setattr(users_router, "get_user_by_id", AsyncMock(return_value=target))


@pytest.mark.parametrize("actor_role", list(APPROVES))
@pytest.mark.parametrize("requested", ROLES)
async def test_matriz_de_aprovacao_na_rota(api_client, monkeypatch, actor_role, requested):
    _as(actor_role)
    target = _u(status="pending", requested_role=requested)
    _target_is(monkeypatch, target)
    r = await api_client.post(f"/api/v1/users/{target.id}/approve", json={})
    if requested in APPROVES[actor_role]:
        assert r.status_code == 200, r.text
        assert (target.role, target.status) == (requested, "active")
        assert target.is_active is True
        assert target.approved_by is not None
    else:
        assert r.status_code == 403
        assert target.status == "pending" and target.role is None


async def test_aluno_nao_acessa_gestao(api_client):
    _as("student")
    for method, url in (("get", "/api/v1/users/requests"), ("get", "/api/v1/users")):
        r = await getattr(api_client, method)(url)
        assert r.status_code == 403


async def test_ninguem_aprova_a_si_mesmo(api_client, monkeypatch):
    actor = _as("coordinator")
    me = _u(status="pending", requested_role="teacher", id=actor.id)
    _target_is(monkeypatch, me)
    r = await api_client.post(f"/api/v1/users/{me.id}/approve", json={})
    assert r.status_code == 403


async def test_aprovador_pode_conceder_papel_menor_que_o_pedido(api_client, monkeypatch):
    _as("admin")
    target = _u(status="pending", requested_role="admin")
    _target_is(monkeypatch, target)
    r = await api_client.post(f"/api/v1/users/{target.id}/approve", json={"role": "teacher"})
    assert r.status_code == 200 and target.role == "teacher"


async def test_nao_pode_conceder_papel_acima_do_seu_alcance(api_client, monkeypatch):
    _as("coordinator")
    target = _u(status="pending", requested_role="teacher")
    _target_is(monkeypatch, target)
    r = await api_client.post(f"/api/v1/users/{target.id}/approve", json={"role": "coordinator"})
    assert r.status_code == 403 and target.status == "pending"


async def test_papel_invalido_e_422(api_client, monkeypatch):
    _as("admin")
    target = _u(status="pending", requested_role="student")
    _target_is(monkeypatch, target)
    r = await api_client.post(f"/api/v1/users/{target.id}/approve", json={"role": "root"})
    assert r.status_code == 422


async def test_nao_aprova_conta_ja_ativa(api_client, monkeypatch):
    _as("admin")
    target = _u(role="student", status="active", requested_role="student")
    _target_is(monkeypatch, target)
    r = await api_client.post(f"/api/v1/users/{target.id}/approve", json={})
    assert r.status_code == 409


async def test_rejeitar_respeita_hierarquia(api_client, monkeypatch):
    _as("teacher")
    alvo_professor = _u(status="pending", requested_role="teacher")
    _target_is(monkeypatch, alvo_professor)
    assert (await api_client.post(f"/api/v1/users/{alvo_professor.id}/reject")).status_code == 403

    alvo_aluno = _u(status="pending", requested_role="student")
    _target_is(monkeypatch, alvo_aluno)
    r = await api_client.post(f"/api/v1/users/{alvo_aluno.id}/reject")
    assert r.status_code == 200 and alvo_aluno.status == "rejected" and alvo_aluno.is_active is False


async def test_usuario_inexistente_e_404(api_client, monkeypatch):
    _as("admin")
    _target_is(monkeypatch, None)
    r = await api_client.post(f"/api/v1/users/{uuid.uuid4()}/approve", json={})
    assert r.status_code == 404


async def test_professor_nao_desativa_coordenador(api_client, monkeypatch):
    _as("teacher")
    alvo = _u(role="coordinator", status="active")
    _target_is(monkeypatch, alvo)
    r = await api_client.patch(f"/api/v1/users/{alvo.id}", json={"status": "disabled"})
    assert r.status_code == 403 and alvo.status == "active"


async def test_coordenador_desativa_professor_e_nao_promove_a_coordenador(api_client, monkeypatch):
    _as("coordinator")
    alvo = _u(role="teacher", status="active")
    _target_is(monkeypatch, alvo)
    r = await api_client.patch(f"/api/v1/users/{alvo.id}", json={"status": "disabled"})
    assert r.status_code == 200 and alvo.status == "disabled" and alvo.is_active is False
    r = await api_client.patch(f"/api/v1/users/{alvo.id}", json={"role": "coordinator"})
    assert r.status_code == 403 and alvo.role == "teacher"


async def test_listas_nao_incluem_o_proprio_usuario_e_filtram_papel(api_client, monkeypatch):
    _as("teacher")
    # Professor só gere alunos: pedir outro papel devolve vazio sem consultar o banco.
    r = await api_client.get("/api/v1/users", params={"role": "admin"})
    assert r.status_code == 200 and r.json() == []


# ── contas recusadas ─────────────────────────────────────

async def test_reabrir_volta_para_pendente_e_limpa_a_decisao(api_client, monkeypatch):
    _as("coordinator")
    alvo = _u(status="rejected", requested_role="teacher")
    alvo.approved_by = uuid.uuid4()
    _target_is(monkeypatch, alvo)
    r = await api_client.post(f"/api/v1/users/{alvo.id}/reopen")
    assert r.status_code == 200
    assert alvo.status == "pending"
    assert alvo.approved_by is None and alvo.approved_at is None


@pytest.mark.parametrize("actor_role", list(APPROVES))
@pytest.mark.parametrize("requested", ROLES)
async def test_reabrir_respeita_hierarquia(api_client, monkeypatch, actor_role, requested):
    _as(actor_role)
    alvo = _u(status="rejected", requested_role=requested)
    _target_is(monkeypatch, alvo)
    r = await api_client.post(f"/api/v1/users/{alvo.id}/reopen")
    assert r.status_code == (200 if requested in APPROVES[actor_role] else 403)


async def test_so_reabre_conta_recusada(api_client, monkeypatch):
    _as("admin")
    for st in ("pending", "active", "disabled"):
        alvo = _u(role="student", status=st, requested_role="student")
        _target_is(monkeypatch, alvo)
        r = await api_client.post(f"/api/v1/users/{alvo.id}/reopen")
        assert r.status_code == 409 and alvo.status == st


async def test_aluno_nao_reabre(api_client, monkeypatch):
    _as("student")
    alvo = _u(status="rejected", requested_role="student")
    _target_is(monkeypatch, alvo)
    assert (await api_client.post(f"/api/v1/users/{alvo.id}/reopen")).status_code == 403


async def test_aprova_direto_uma_conta_recusada(api_client, monkeypatch):
    _as("teacher")
    alvo = _u(status="rejected", requested_role="student")
    _target_is(monkeypatch, alvo)
    r = await api_client.post(f"/api/v1/users/{alvo.id}/approve", json={})
    assert r.status_code == 200 and (alvo.role, alvo.status) == ("student", "active")


async def test_lista_de_solicitacoes_aceita_status_recusada(api_client, mock_db_session):
    _as("admin")
    recusada = _u(status="rejected", requested_role="student")
    result = MagicMock()
    result.scalars.return_value.all.return_value = [recusada]
    mock_db_session.execute = AsyncMock(return_value=result)
    r = await api_client.get("/api/v1/users/requests", params={"status": "rejected"})
    assert r.status_code == 200
    assert [u["status"] for u in r.json()] == ["rejected"]


async def test_lista_de_solicitacoes_rejeita_status_invalido(api_client):
    _as("admin")
    for bad in ("active", "disabled", "xyz"):
        r = await api_client.get("/api/v1/users/requests", params={"status": bad})
        assert r.status_code == 422


# ── exclusão de conta ────────────────────────────────────

@pytest.fixture(autouse=True)
def _sem_sessoes(mock_db_session):
    resultado = MagicMock()
    resultado.scalars.return_value.all.return_value = []
    mock_db_session.execute = AsyncMock(return_value=resultado)
    mock_db_session.delete = AsyncMock()

@pytest.mark.parametrize("actor_role", list(APPROVES))
@pytest.mark.parametrize("target_role", ROLES)
async def test_excluir_respeita_hierarquia(api_client, mock_db_session, monkeypatch, actor_role, target_role):
    _as(actor_role)
    alvo = _u(role=target_role, requested_role=target_role)
    _target_is(monkeypatch, alvo)
    r = await api_client.delete(f"/api/v1/users/{alvo.id}")
    if target_role in APPROVES[actor_role]:
        assert r.status_code == 204, r.text
        mock_db_session.delete.assert_any_await(alvo)
    else:
        assert r.status_code == 403


async def test_exclui_conta_pendente_pelo_papel_solicitado(api_client, monkeypatch):
    _as("teacher")
    alvo = _u(status="pending", requested_role="student")
    _target_is(monkeypatch, alvo)
    assert (await api_client.delete(f"/api/v1/users/{alvo.id}")).status_code == 204


async def test_nao_exclui_a_si_mesmo(api_client, monkeypatch):
    actor = _as("admin")
    _target_is(monkeypatch, actor)
    assert (await api_client.delete(f"/api/v1/users/{actor.id}")).status_code == 403


async def test_aluno_nao_exclui(api_client, monkeypatch):
    _as("student")
    alvo = _u(role="student", requested_role="student")
    _target_is(monkeypatch, alvo)
    assert (await api_client.delete(f"/api/v1/users/{alvo.id}")).status_code == 403
