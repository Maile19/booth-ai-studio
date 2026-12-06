from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_current_user
from app.core.config import settings
from app.core.security import (
    AUTH_COOKIE_NAME,
    create_access_token,
    decode_access_token,
    verify_password,
)
from app.db.models import User
from app.db.session import get_db

__all__ = ["router", "get_current_user", "get_current_admin"]

router = APIRouter()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def _is_secure(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme).lower() == "https"


def _set_session_cookie(response: Response, token: str, request: Request) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=settings.access_token_ttl_seconds,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_is_secure(request),
    )


@router.post("/auth/login")
async def login(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    user = await db.scalar(select(User).where(User.email == form_data.username))
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
        )
    token = create_access_token(user.email, user.role)
    _set_session_cookie(response, token, request)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
        "expires_in": settings.access_token_ttl_seconds,
    }


@router.post("/auth/sync-cookie")
async def sync_cookie(
    request: Request,
    response: Response,
    token: str | None = Security(oauth2_scheme),
):
    if not token or decode_access_token(token) is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        )
    _set_session_cookie(response, token, request)
    return {"ok": True}


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        samesite="lax",
        secure=_is_secure(request),
    )
    return {"ok": True}


@router.get("/auth/me")
async def get_me(user: User = Depends(get_current_user)):
    return {"email": user.email, "role": user.role, "name": user.name}
