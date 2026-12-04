"""Dependency bersama.

CATATAN: autentikasi belum ada di Fase 1.x. Untuk sementara semua request
diatribusikan ke user demo hasil seed. Ganti fungsi ini saat fase auth dikerjakan.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.session import get_db


async def get_current_user(db: AsyncSession = Depends(get_db)) -> User:
    result = await db.execute(select(User).where(User.role == "user").order_by(User.created_at))
    user = result.scalars().first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_412_PRECONDITION_FAILED,
            detail="Belum ada user di database. Jalankan `uv run python scripts/seed.py`.",
        )
    return user
