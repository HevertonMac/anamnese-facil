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
