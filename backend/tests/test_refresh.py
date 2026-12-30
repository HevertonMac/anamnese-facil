"""Renovação de sessão: refresh token rotativo em cookie httpOnly."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.modules.auth import service
from conftest import anonymous

NOW = datetime.now(timezone.utc)


def _user(status="active", role="student"):
    u = MagicMock()
    u.id = uuid.uuid4()
    u.email = "a@b.com"
    u.full_name = "Ana"
    u.role = role
    u.status = status
    u.is_active = status == "active"
    u.avatar_url = None
    u.requested_role = None
    return u


def _row(user, *, expires=None, revoked=None):
    r = MagicMock()
    r.user_id = user.id
    r.expires_at = expires or NOW + timedelta(days=1)
    r.revoked_at = revoked
    return r


def _db(row, user):
    db = AsyncMock()
    db.add = MagicMock()
    seq = []
    for v in (row, user):
        res = MagicMock()
        res.scalar_one_or_none.return_value = v
        seq.append(res)
    db.execute = AsyncMock(side_effect=seq)
    return db


@pytest.mark.asyncio
async def test_refresh_valido_rotaciona():
    u = _user()
    row = _row(u)
    db = _db(row, u)
    user, new_raw = await service.rotate_refresh_token(db, "tok")
    assert user is u and new_raw
    assert row.revoked_at is not None
    db.add.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("kw", [
    {"expires": NOW - timedelta(seconds=1)},
    {"revoked": NOW - timedelta(minutes=5)},
])
async def test_refresh_expirado_ou_revogado_401(kw):
    u = _user()
    with pytest.raises(HTTPException) as e:
        await service.rotate_refresh_token(_db(_row(u, **kw), u), "tok")
    assert e.value.status_code == 401


@pytest.mark.asyncio
async def test_refresh_desconhecido_401():
    with pytest.raises(HTTPException) as e:
        await service.rotate_refresh_token(_db(None, None), "tok")
    assert e.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("st", ["disabled", "rejected", "pending"])
async def test_usuario_desativado_nao_renova(st):
    u = _user(status=st)
    with pytest.raises(HTTPException) as e:
        await service.rotate_refresh_token(_db(_row(u), u), "tok")
    assert e.value.status_code == 401


@pytest.mark.asyncio
async def test_reuso_na_janela_de_graca_nao_rotaciona():
    u = _user()
    row = _row(u, revoked=NOW - timedelta(seconds=3))
    db = _db(row, u)
    user, new_raw = await service.rotate_refresh_token(db, "tok")
    assert user is u and new_raw is None
    db.add.assert_not_called()


# ── endpoints ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_endpoint_refresh_sem_cookie_401(api_client):
    anonymous()
    r = await api_client.post("/api/v1/auth/refresh")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_endpoint_refresh_ok_devolve_token_e_cookie(api_client, monkeypatch):
    u = _user()
    monkeypatch.setattr("app.modules.auth.router.rotate_refresh_token", AsyncMock(return_value=(u, "novo")))
    api_client.cookies.set("ausculta_refresh", "velho", path="/api/v1/auth")
    r = await api_client.post("/api/v1/auth/refresh")
    assert r.status_code == 200
    assert r.json()["access_token"] and r.json()["user"]["email"] == "a@b.com"
    sc = r.headers["set-cookie"]
    assert "ausculta_refresh=novo" in sc and "HttpOnly" in sc


@pytest.mark.asyncio
async def test_endpoint_refresh_usuario_desativado_401_e_limpa_cookie(api_client):
    u = _user(status="disabled")
    db = api_client  # noqa: F841 (db é o mock da fixture; usamos o serviço real abaixo)
    from app.main import app
    from app.db.database import get_db

    mock = _db(_row(u), u)

    async def _o():
        yield mock
    app.dependency_overrides[get_db] = _o
    api_client.cookies.set("ausculta_refresh", "tok", path="/api/v1/auth")
    r = await api_client.post("/api/v1/auth/refresh")
    assert r.status_code == 401
    assert "ausculta_refresh=" in r.headers.get("set-cookie", "")


@pytest.mark.asyncio
async def test_logout_revoga(api_client, monkeypatch):
    rev = AsyncMock()
    monkeypatch.setattr("app.modules.auth.router.revoke_refresh_token", rev)
    api_client.cookies.set("ausculta_refresh", "tok", path="/api/v1/auth")
    r = await api_client.post("/api/v1/auth/logout")
    assert r.status_code == 204
    rev.assert_awaited_once()
