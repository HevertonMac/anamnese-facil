"""Login com Google: rota /auth/google e criação/vínculo de contas."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.modules.auth import router as auth_router
from app.modules.auth import service
from conftest import anonymous

CLAIMS = {"sub": "g-123", "email": "Ana@Exemplo.com", "email_verified": True,
          "name": "Ana", "picture": "http://img/a.png",
          "iss": "https://accounts.google.com"}


def _user(**kw):
    u = MagicMock()
    u.id = uuid.uuid4()
    u.email = kw.get("email", "ana@exemplo.com")
    u.full_name = "Ana"
    u.role = kw.get("role")
    u.status = kw.get("status", "pending")
    u.is_active = u.status == "active"
    u.avatar_url = None
    u.requested_role = kw.get("requested_role")
    return u


def _db_returning(*results):
    """DB cujas consultas sucessivas devolvem `results` (None = não achou)."""
    db = AsyncMock()
    db.add = MagicMock()
    seq = []
    for r in results:
        res = MagicMock()
        res.scalar_one_or_none.return_value = r
        seq.append(res)
    db.execute = AsyncMock(side_effect=seq)
    return db


# ── serviço ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_conta_nova_fica_pendente_com_papel_solicitado(monkeypatch):
    monkeypatch.setenv("INITIAL_ADMIN_EMAIL", "")
    db = _db_returning(None, None)  # nem por sub, nem por e-mail
    user = await service.get_or_create_google_user(db, CLAIMS, "teacher")
    assert user.status == "pending"
    assert user.role is None
    assert user.requested_role == "teacher"
    assert user.email == "ana@exemplo.com"  # normalizado
    db.add.assert_called_once()


@pytest.mark.asyncio
async def test_admin_inicial_vira_admin_ativo(monkeypatch):
    monkeypatch.setenv("INITIAL_ADMIN_EMAIL", "ana@exemplo.com")
    db = _db_returning(None, None)
    user = await service.get_or_create_google_user(db, CLAIMS, "student")
    assert (user.role, user.status, user.is_active) == ("admin", "active", True)


@pytest.mark.asyncio
async def test_conta_legada_e_vinculada_por_email(monkeypatch):
    monkeypatch.setenv("INITIAL_ADMIN_EMAIL", "")
    legado = _user(role="teacher", status="active")
    legado.google_sub = None
    db = _db_returning(None, legado)
    user = await service.get_or_create_google_user(db, CLAIMS, None)
    assert user is legado
    assert legado.google_sub == "g-123"
    assert legado.role == "teacher" and legado.status == "active"  # preserva acesso


@pytest.mark.asyncio
async def test_usuario_ativo_nao_troca_papel_ao_logar(monkeypatch):
    monkeypatch.setenv("INITIAL_ADMIN_EMAIL", "")
    ativo = _user(role="student", status="active", requested_role="student")
    db = _db_returning(ativo)
    await service.get_or_create_google_user(db, CLAIMS, "admin")
    assert ativo.role == "student"
    assert ativo.requested_role == "student"


@pytest.mark.asyncio
async def test_token_sem_email_verificado_e_recusado(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setattr(service, "_verify_google_token_sync",
                        lambda t: {**CLAIMS, "email_verified": False})
    with pytest.raises(HTTPException) as e:
        await service.verify_google_token("x")
    assert e.value.status_code == 401


@pytest.mark.asyncio
async def test_token_invalido_do_google_vira_401(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")

    def boom(_):
        raise ValueError("bad audience")

    monkeypatch.setattr(service, "_verify_google_token_sync", boom)
    with pytest.raises(HTTPException) as e:
        await service.verify_google_token("x")
    assert e.value.status_code == 401


# ── rota ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_rota_pendente_nao_recebe_token(api_client, monkeypatch):
    anonymous()
    monkeypatch.setattr(auth_router, "verify_google_token", AsyncMock(return_value=CLAIMS))
    monkeypatch.setattr(auth_router, "get_or_create_google_user",
                        AsyncMock(return_value=_user(status="pending", requested_role="student")))
    r = await api_client.post("/api/v1/auth/google", json={"id_token": "t", "requested_role": "student"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending"
    assert body["access_token"] is None


@pytest.mark.asyncio
async def test_rota_ativo_recebe_token_com_sub_igual_ao_id(api_client, monkeypatch):
    anonymous()
    u = _user(role="teacher", status="active")
    monkeypatch.setattr(auth_router, "verify_google_token", AsyncMock(return_value=CLAIMS))
    monkeypatch.setattr(auth_router, "get_or_create_google_user", AsyncMock(return_value=u))
    r = await api_client.post("/api/v1/auth/google", json={"id_token": "t"})
    body = r.json()
    assert body["status"] == "active" and body["access_token"]
    assert service.decode_token(body["access_token"])["sub"] == str(u.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("st", ["rejected", "disabled"])
async def test_rota_rejeitado_ou_desativado_sem_token(api_client, monkeypatch, st):
    anonymous()
    monkeypatch.setattr(auth_router, "verify_google_token", AsyncMock(return_value=CLAIMS))
    monkeypatch.setattr(auth_router, "get_or_create_google_user",
                        AsyncMock(return_value=_user(role="student", status=st)))
    r = await api_client.post("/api/v1/auth/google", json={"id_token": "t"})
    assert r.json()["status"] == st and r.json()["access_token"] is None


@pytest.mark.asyncio
async def test_rota_papel_solicitado_invalido_e_422(api_client):
    anonymous()
    r = await api_client.post("/api/v1/auth/google", json={"id_token": "t", "requested_role": "root"})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_me_sem_token_e_negado(api_client):
    anonymous()
    r = await api_client.get("/api/v1/auth/me")
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_get_current_user_recusa_conta_pendente_ou_sem_papel(monkeypatch):
    from fastapi.security import HTTPAuthorizationCredentials

    token = service.create_access_token({"sub": str(uuid.uuid4())})
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    for u in (_user(status="pending"), _user(status="disabled", role="student"),
              _user(status="active", role=None)):
        monkeypatch.setattr(auth_router, "get_user_by_id", AsyncMock(return_value=u))
        with pytest.raises(HTTPException) as e:
            await auth_router.get_current_user(creds, AsyncMock())
        assert e.value.status_code == 401
