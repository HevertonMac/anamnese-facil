"""Auth endpoints: /auth/google e /auth/me, mais as dependências de autorização."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import User
from app.modules.auth import roles
from app.modules.auth.schemas import GoogleLoginRequest, GoogleLoginResponse, UserOut
from app.modules.auth.service import (
    create_access_token,
    decode_token,
    get_or_create_google_user,
    get_user_by_id,
    verify_google_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer()


def user_out(user: User) -> UserOut:
    return UserOut(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        status=user.status,
        avatar_url=user.avatar_url,
        requested_role=user.requested_role,
    )


# ──────────────────────────────────────────────
# Dependency: current user from Bearer token
# ──────────────────────────────────────────────

async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido ou expirado",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(credentials.credentials)
        user_id = uuid.UUID(str(payload.get("sub")))
    except (JWTError, ValueError):
        raise credentials_exception

    user = await get_user_by_id(db, user_id)
    # O papel e o status vêm sempre do banco: desativar/rebaixar vale na hora.
    if not user or user.status != roles.ACTIVE or not roles.is_valid_role(user.role):
        raise credentials_exception
    return user


STAFF_ROLES = roles.STAFF_ROLES


def is_staff(user: User) -> bool:
    return user.role in STAFF_ROLES


def require_role(*allowed: str):
    """Dependência: exige que o usuário tenha um dos papéis informados."""
    async def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado")
        return user
    return _dep


async def require_staff(user: User = Depends(get_current_user)) -> User:
    """Admin, coordenador ou professor: criam casos e veem o caso completo (gabarito)."""
    if not is_staff(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito a professores, coordenadores e administradores",
        )
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != roles.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito a administradores",
        )
    return user


# ──────────────────────────────────────────────
# Endpoints
# ──────────────────────────────────────────────

@router.post("/google", response_model=GoogleLoginResponse)
async def google_login(body: GoogleLoginRequest, db: AsyncSession = Depends(get_db)):
    """Entra com o ID token do Google.

    Conta ativa → devolve JWT. Conta nova/pendente/rejeitada/desativada → devolve só o
    `status`, para o frontend mostrar a tela correspondente.
    """
    if body.requested_role is not None and not roles.is_valid_role(body.requested_role):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Papel solicitado inválido")

    claims = await verify_google_token(body.id_token)
    user = await get_or_create_google_user(db, claims, body.requested_role)

    if user.status != roles.ACTIVE or not roles.is_valid_role(user.role):
        return GoogleLoginResponse(status=user.status, user=user_out(user))

    token = create_access_token({"sub": str(user.id), "role": user.role})
    return GoogleLoginResponse(status=roles.ACTIVE, access_token=token, user=user_out(user))


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)):
    """Retorna dados do usuário autenticado."""
    return user_out(current_user)
