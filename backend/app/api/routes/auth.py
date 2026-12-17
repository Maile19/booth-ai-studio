import hmac
import logging
import re
import secrets
from urllib.parse import quote, unquote, urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_current_user
from app.core.config import settings
from app.core.security import (
    AUTH_COOKIE_NAME,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.models import User
from app.db.session import get_db

logger = logging.getLogger("booth.auth")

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


class RegisterBody(BaseModel):
    name: str = ""
    email: str = ""
    password: str = ""


EMAIL_RE = re.compile(r"\S+@\S+\.\S+")


@router.post("/auth/register")
async def register(
    request: Request,
    response: Response,
    payload: RegisterBody,
    db: AsyncSession = Depends(get_db),
):
    """Pendaftaran akun mandiri. Role selalu `user`; field asing diabaikan."""
    name = (payload.name or "").strip()
    email = (payload.email or "").strip().lower()
    password = payload.password or ""
    if not name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nama wajib diisi")
    if len(name) > 120:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nama maksimal 120 karakter")
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Format email tidak valid")
    if len(password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Password minimal 6 karakter"
        )
    existing = await db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email sudah terdaftar. Silakan masuk."
        )
    user = User(name=name, email=email, password_hash=hash_password(password), role="user")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    token = create_access_token(user.email, user.role)
    _set_session_cookie(response, token, request)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
        "expires_in": settings.access_token_ttl_seconds,
    }


@router.get("/auth/providers")
async def auth_providers():
    """Provider OAuth yang terkonfigurasi. Frontend menyembunyikan sisanya."""
    return {
        "google": bool(settings.google_client_id and settings.google_client_secret),
    }


@router.get("/auth/session-token")
async def session_token(user: User = Depends(get_current_user)):
    """Tukar sesi cookie menjadi token Bearer untuk SPA (bootstrap pasca-OAuth)."""
    token = create_access_token(user.email, user.role)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
        "expires_in": settings.access_token_ttl_seconds,
    }


# ---------------------------------------------------------------------------
# OAuth login (Google): authorization-code flow yang digerakkan backend
# ---------------------------------------------------------------------------

OAUTH_STATE_COOKIE = "oauth_state"
OAUTH_NEXT_COOKIE = "oauth_next"
OAUTH_STATE_TTL_SECONDS = 10 * 60
OAUTH_HTTP_TIMEOUT_SECONDS = 15.0

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class OAuthError(Exception):
    """Kegagalan bicara dengan provider OAuth (tidak pernah membocorkan secret)."""


def _safe_next(value: str | None) -> str:
    """Cerminan resolvePostLoginPath di frontend: cegah open-redirect & loop login."""
    if not value:
        return "/"
    target = value.strip()
    if (
        not target.startswith("/")
        or target.startswith("//")
        or target.startswith("/\\")
        or target == "/login"
        or target.startswith("/login?")
        or target.startswith("/login/")
    ):
        return "/"
    return target


def _provider_config(provider: str) -> tuple[str, str] | None:
    if provider != "google":
        return None
    client_id, client_secret = settings.google_client_id, settings.google_client_secret
    if not client_id or not client_secret:
        return None
    return client_id, client_secret


def _redirect_uri(provider: str) -> str:
    return f"{settings.public_base_url}/api/auth/{provider}/callback"


def _clear_oauth_cookies(response: Response, request: Request) -> None:
    for key in (OAUTH_STATE_COOKIE, OAUTH_NEXT_COOKIE):
        response.delete_cookie(key, path="/api/auth", samesite="lax", secure=_is_secure(request))


def _oauth_error(request: Request, next_url: str, message: str) -> RedirectResponse:
    response = RedirectResponse(
        f"/login?oauth=error&message={quote(message)}&next={quote(next_url)}",
        status_code=302,
    )
    _clear_oauth_cookies(response, request)
    return response


@router.get("/auth/{provider}/login")
async def oauth_login(provider: str, request: Request, next: str | None = None):
    if provider != "google":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Provider tidak dikenal"
        )
    config = _provider_config(provider)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login Google belum dikonfigurasi",
        )
    client_id, _ = config
    safe_next = _safe_next(next)
    nonce = secrets.token_urlsafe(24)
    redirect_uri = _redirect_uri(provider)
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": nonce,
    }
    auth_url = f"{GOOGLE_AUTHORIZE_URL}?{urlencode(params)}"
    response = RedirectResponse(auth_url, status_code=302)
    secure = _is_secure(request)
    response.set_cookie(
        OAUTH_STATE_COOKIE,
        nonce,
        max_age=OAUTH_STATE_TTL_SECONDS,
        path="/api/auth",
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    response.set_cookie(
        OAUTH_NEXT_COOKIE,
        quote(safe_next, safe=""),
        max_age=OAUTH_STATE_TTL_SECONDS,
        path="/api/auth",
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    return response


async def _fetch_oauth_profile(
    provider: str, config: tuple[str, str], code: str
) -> dict[str, str | None]:
    """Tukar code menjadi token lalu ambil profil. Murni httpx + timeout."""
    client_id, client_secret = config
    redirect_uri = _redirect_uri(provider)
    if provider != "google":
        raise OAuthError(f"provider {provider} tidak dikenal")
    try:
        async with httpx.AsyncClient(timeout=OAUTH_HTTP_TIMEOUT_SECONDS) as client:
            token_res = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            token_res.raise_for_status()
            access_token = token_res.json().get("access_token")
            if not access_token:
                raise OAuthError("token Google kosong")
            user_res = await client.get(
                GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
            )
            user_res.raise_for_status()
            data = user_res.json()
            return {"email": data.get("email"), "name": data.get("name")}
    except httpx.HTTPError as exc:
        raise OAuthError(f"provider {provider} tidak merespons") from exc
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise OAuthError(f"respons {provider} tidak valid") from exc


@router.get("/auth/{provider}/callback")
async def oauth_callback(
    provider: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    try:
        next_url = _safe_next(unquote(request.cookies.get(OAUTH_NEXT_COOKIE, "") or ""))
    except (ValueError, TypeError):
        next_url = "/"
    if provider != "google":
        return _oauth_error(request, next_url, "Provider tidak dikenal")
    config = _provider_config(provider)
    if config is None:
        return _oauth_error(request, next_url, "Login Google belum dikonfigurasi")
    if error:
        return _oauth_error(request, next_url, "Login dibatalkan")
    expected = request.cookies.get(OAUTH_STATE_COOKIE) or ""
    if not state or not expected or not hmac.compare_digest(state, expected):
        return _oauth_error(request, next_url, "Sesi login kadaluarsa. Silakan coba lagi.")
    if not code:
        return _oauth_error(request, next_url, "Kode otorisasi tidak valid")
    try:
        profile = await _fetch_oauth_profile(provider, config, code)
    except OAuthError as exc:
        logger.warning("oauth %s gagal: %s", provider, exc)
        return _oauth_error(request, next_url, "Gagal memverifikasi akun. Silakan coba lagi.")
    email = ((profile.get("email") or "").strip().lower())
    if not email or not EMAIL_RE.match(email):
        return _oauth_error(request, next_url, "Akun tidak memiliki email yang bisa dipakai")
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        name = ((profile.get("name") or "").strip() or email.split("@")[0])[:120]
        # Akun OAuth tidak punya password: isi hash acak yang tak tertebak agar
        # login password untuk email ini mustahil (kolom NOT NULL, tanpa migrasi).
        user = User(
            name=name,
            email=email,
            password_hash=hash_password(secrets.token_urlsafe(48)),
            role="user",
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    token = create_access_token(user.email, user.role)
    response = RedirectResponse(
        f"/login?oauth=done&next={quote(next_url)}", status_code=302
    )
    _clear_oauth_cookies(response, request)
    _set_session_cookie(response, token, request)
    return response
