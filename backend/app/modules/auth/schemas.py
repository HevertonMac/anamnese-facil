"""Pydantic schemas for authentication."""
from __future__ import annotations
from typing import Optional

from pydantic import BaseModel


class GoogleLoginRequest(BaseModel):
    id_token: str
    # Só vale no primeiro acesso (conta ainda pendente). Valores: student|teacher|coordinator|admin
    requested_role: Optional[str] = None


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: Optional[str] = None
    is_active: bool
    status: str
    avatar_url: Optional[str] = None
    requested_role: Optional[str] = None

    model_config = {"from_attributes": True}


class GoogleLoginResponse(BaseModel):
    """`access_token` só vem quando a conta está ativa."""
    status: str  # pending | active | rejected | disabled
    access_token: Optional[str] = None
    token_type: str = "bearer"
    user: Optional[UserOut] = None


class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
