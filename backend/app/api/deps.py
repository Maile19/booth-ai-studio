"""Sumber tunggal untuk autentikasi: JWT signed via header Bearer atau cookie."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AUTH_COOKIE_NAME, decode_access_token
from app.db.models import User
from app.db.session import get_db

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    token: str | None = Security(oauth2_scheme),
) -> User:
    raw_token = token or request.cookies.get(AUTH_COOKIE_NAME)
    if not raw_token:
        raise _unauthorized("Not authenticated")
    payload = decode_access_token(raw_token)
    if payload is None:
        raise _unauthorized("Invalid or expired token")
    result = await db.execute(select(User).where(User.email == payload["sub"]))
    user = result.scalars().first()
    if user is None:
        raise _unauthorized("Invalid token")
    return user


async def get_current_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not an admin"
        )
    return user
