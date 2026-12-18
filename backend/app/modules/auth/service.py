"""Auth service: JWT, validação do ID token do Google e contas de usuário."""
from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from jose import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.modules.auth import roles

_DEFAULT_SECRET = "changeme-secret-key"
SECRET_KEY = os.environ.get("SECRET_KEY", _DEFAULT_SECRET)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", 30))

if SECRET_KEY == _DEFAULT_SECRET and os.environ.get("ENVIRONMENT", "").lower() == "production":
    raise RuntimeError("SECRET_KEY não definida: configure um valor seguro em produção")


def _google_client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "")


def _initial_admin_email() -> str:
    return os.environ.get("INITIAL_ADMIN_EMAIL", "").strip().lower()


# ──────────────────────────────────────────────
# JWT helpers
# ──────────────────────────────────────────────

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """Raises JWTError if invalid or expired."""
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])


# ──────────────────────────────────────────────
# Google ID token
# ──────────────────────────────────────────────

def _verify_google_token_sync(token: str) -> dict:
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token

    return id_token.verify_oauth2_token(
        token, g_requests.Request(), _google_client_id(), clock_skew_in_seconds=10
    )


async def verify_google_token(token: str) -> dict:
    """Valida assinatura, audiência e expiração do ID token do Google.

    Retorna os claims (sub, email, name, picture...). Levanta 401 se inválido
    ou se o e-mail não for verificado.
    """
    if not _google_client_id():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login com Google não configurado (GOOGLE_CLIENT_ID)",
        )
    from google.auth.exceptions import TransportError

    try:
        try:
            claims = await asyncio.to_thread(_verify_google_token_sync, token)
        except TransportError:
            # Servidor recém-acordado: a busca das chaves públicas do Google pode falhar
            # uma vez. Tenta de novo antes de desistir.
            await asyncio.sleep(1)
            claims = await asyncio.to_thread(_verify_google_token_sync, token)
    except TransportError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Não foi possível contatar o Google agora. Tente novamente.",
        )
    except ValueError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token do Google inválido")
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token do Google inválido")
    if not claims.get("email") or not claims.get("email_verified"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-mail do Google não verificado")
    return claims


# ──────────────────────────────────────────────
# DB helpers
# ──────────────────────────────────────────────

async def get_user_by_id(db: AsyncSession, user_id: uuid.UUID) -> Optional[User]:
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_user_by_google_sub(db: AsyncSession, sub: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.google_sub == sub))
    return result.scalar_one_or_none()


def _activate_as_admin(user: User) -> None:
    user.role = roles.ADMIN
    user.status = roles.ACTIVE
    user.is_active = True
    user.approved_at = datetime.now(timezone.utc)


async def get_or_create_google_user(
    db: AsyncSession, claims: dict, requested_role: Optional[str]
) -> User:
    """Localiza a conta pelo `sub` do Google (ou vincula por e-mail) ou cria uma pendente.

    O e-mail em INITIAL_ADMIN_EMAIL vira admin ativo no primeiro login.
    """
    sub: str = claims["sub"]
    email: str = claims["email"].strip().lower()
    name: str = claims.get("name") or email.split("@")[0]
    picture: Optional[str] = claims.get("picture")

    user = await get_user_by_google_sub(db, sub)
    if user is None:
        user = await get_user_by_email(db, email)  # vincula conta legada pelo e-mail

    if user is None:
        user = User(
            email=email,
            full_name=name,
            google_sub=sub,
            avatar_url=picture,
            status=roles.PENDING,
            requested_role=requested_role,
            is_active=False,
        )
        db.add(user)
    else:
        user.google_sub = sub
        user.avatar_url = picture or user.avatar_url
        if user.status == roles.PENDING and requested_role:
            user.requested_role = requested_role

    if email == _initial_admin_email() and user.role != roles.ADMIN:
        _activate_as_admin(user)

    await db.commit()
    await db.refresh(user)
    return user
