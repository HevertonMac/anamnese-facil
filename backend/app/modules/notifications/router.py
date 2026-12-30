"""Endpoint interno para o agendador externo (cron). Protegido por segredo, não por login."""
from __future__ import annotations

import hmac
import os

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.notifications import service

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/reminders")
async def run_reminders(x_cron_secret: str | None = Header(default=None), db: AsyncSession = Depends(get_db)):
    """Envia os lembretes de prazo (24 h). Chamar de hora em hora, de fora (ex.: GitHub Actions).
    Também serve para acordar o servidor hibernado."""
    secret = os.environ.get("CRON_SECRET", "")
    if not secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "CRON_SECRET não configurado")
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret, secret):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Segredo inválido")
    return await service.send_deadline_reminders(db)
