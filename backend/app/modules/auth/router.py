"""Auth endpoints: /auth/google e /auth/me, mais as dependências de autorização."""
from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import User
from app.modules.auth import roles
from app.modules.auth.schemas import GoogleLoginRequest, GoogleLoginResponse, RefreshResponse, UserOut
from app.modules.auth.service import (
    create_access_token,
    decode_token,
    get_or_create_google_user,
    get_user_by_id,
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
    verify_google_token,
    REFRESH_TOKEN_EXPIRE_DAYS,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer()

REFRESH_COOKIE = "ausculta_refresh"


def _set_refresh_cookie(response: Response, raw: str) -> None:
    """Cookie httpOnly. Em produção o frontend (Vercel) e a API (Render) são sites diferentes,
    então precisa de SameSite=None; Secure. Em dev (http, mesmo host) usa Lax."""
    prod = os.environ.get("ENVIRONMENT", "").lower() == "production"
    response.set_cookie(
        REFRESH_COOKIE, raw,
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        httponly=True,
        secure=prod,
        samesite="none" if prod else "lax",
        path="/api/v1/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    prod = os.environ.get("ENVIRONMENT", "").lower() == "production"
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth", secure=prod,
                           samesite="none" if prod else "lax", httponly=True)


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
async def google_login(body: GoogleLoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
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
    _set_refresh_cookie(response, await issue_refresh_token(db, user))
    return GoogleLoginResponse(status=roles.ACTIVE, access_token=token, user=user_out(user))


@router.post("/refresh", response_model=RefreshResponse, responses={401: {"description": "Sessão expirada"}})
async def refresh(
    response: Response,
    ausculta_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Renova a sessão a partir do cookie httpOnly. Usuário desativado/rejeitado recebe 401."""
    if not ausculta_refresh:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão expirada")
    try:
        user, new_raw = await rotate_refresh_token(db, ausculta_refresh)
    except HTTPException as exc:
        # Levantar a exceção descartaria o cookie do `response`; devolve a resposta já com a limpeza.
        denied = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        _clear_refresh_cookie(denied)
        return denied
    if new_raw:
        _set_refresh_cookie(response, new_raw)
    token = create_access_token({"sub": str(user.id), "role": user.role})
    return RefreshResponse(access_token=token, user=user_out(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    ausculta_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
):
    if ausculta_refresh:
        await revoke_refresh_token(db, ausculta_refresh)
    _clear_refresh_cookie(response)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)):
    """Retorna dados do usuário autenticado."""
    return user_out(current_user)
