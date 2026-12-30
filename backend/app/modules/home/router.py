"""GET /home/teacher: dados da tela inicial do docente em uma chamada."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import User
from app.modules.auth.router import require_staff
from app.modules.home import service
from app.modules.home.schemas import HomeOut

router = APIRouter(prefix="/home", tags=["home"])


@router.get("/teacher", response_model=HomeOut)
async def teacher_home(actor: User = Depends(require_staff), db: AsyncSession = Depends(get_db)):
    return await service.build_home(db, actor)
