"""Satu pintu untuk gateway Vision/LLM OpenAI-compatible.

Kenapa file terpisah:
  * `asset_classifier` dan `reference_classifier` memakai protokol yang sama
    (OpenAI chat completions + JSON extraction), jadi fallback gateway tidak
    perlu diimplementasikan dua kali.
  * Bila `ASSET_CLASSIFY_API_URL` / `ASSET_CLASSIFY_API_KEY` belum diisi, modul
    ini otomatis memakai gateway yang sudah dikonfigurasi di lingkungan
    (default: 9Router lokal di 127.0.0.1:8080, model "open1"). Dengan begitu
    Vision auto-classification jalan out-of-the-box di production tanpa
    mengatur ulang credensial.

Aturan keamanan:
  * Secret tidak pernah ikut log/response; hanya URL & model yang dilog.
  * Semua kegagalan jaringan/HTTP/JSON mengembalikan None, bukan raise —
    pemanggil tetap punya fallback keyword.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger("booth.vision_gateway")

# Default gateway lokal yang sudah ada di VPS (coding/agent gateway, OpenAI-compatible).
DEFAULT_GATEWAY_URL = "http://127.0.0.1:8080/v1/chat/completions"
DEFAULT_GATEWAY_MODEL = "open1"


def resolve_vision_config() -> tuple[str, str | None, str, float] | None:
    """Kembalikan (url, api_key, model, timeout) atau bila fallback dimatikan."""
    explicit_url = getattr(settings, "asset_classify_api_url", None)
    explicit_key = getattr(settings, "asset_classify_api_key", None)
    gateway_url = getattr(settings, "vision_gateway_url", None) or DEFAULT_GATEWAY_URL
    gateway_key = getattr(settings, "vision_gateway_api_key", None)
    gateway_model = getattr(settings, "vision_gateway_model", None) or DEFAULT_GATEWAY_MODEL
    model = getattr(settings, "asset_classify_model", None) or gateway_model
    timeout = float(getattr(settings, "vision_timeout_seconds", 8.0) or 8.0)

    auto_fallback = bool(getattr(settings, "asset_classify_auto_fallback", True))
    if not explicit_url and not auto_fallback:
        # Mode keyword-only yang eksplisit (umumnya untuk test/CI tanpa jaringan).
        return None

    url = explicit_url or gateway_url
    api_key = explicit_key or gateway_key
    if not api_key:
        # 9Router sering dipakai tanpa key; dukung juga gateway OpenAI/LLM lain.
        for env_key in ("LLM_API_KEY", "9ROUTER_API_KEY", "OPENAI_API_KEY"):
            api_key = os.getenv(env_key)
            if api_key:
                break
    return url, api_key, model, timeout


def _looks_like_json(resp: httpx.Response) -> bool:
    """Cek header/content-type sebelum memanggil resp.json() (aman untuk SSE)."""
    try:
        ctype = (resp.headers.get("content-type") or "").lower()
        if "application/json" in ctype or "json" in ctype:
            return True
        # Beberapa gateway tidak mengisi content-type; deteksi dari awal body.
        body = resp.content[:1].lstrip()
        return body.startswith(b"{") or body.startswith(b"[")
    except Exception:  # noqa: BLE001
        return False


def _parse_sse(text: str | None) -> str | None:
    """Parse response SSE (data: {...}) menjadi teks terpadu."""
    if not text:
        return None
    parts: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        choices = obj.get("choices") or []
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                delta = first.get("delta")
                if isinstance(delta, dict) and delta.get("content"):
                    parts.append(str(delta["content"]))
                elif first.get("text"):
                    parts.append(str(first["text"]))
        elif obj.get("text"):
            parts.append(str(obj["text"]))
    return "".join(parts) or None


def _extract_content(body: dict[str, Any]) -> str | None:
    """Ekstrak teks jawaban dari berbagai shape gateway yang umum dipakai."""
    if not isinstance(body, dict):
        return None

    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    parts: list[str] = []
                    for chunk in content:
                        if isinstance(chunk, dict):
                            parts.append(str(chunk.get("text") or chunk.get("content") or ""))
                        else:
                            parts.append(str(chunk))
                    return "".join(parts)
            # Gemini/provider lain kadang memakai `text` langsung.
            if first.get("text"):
                return str(first["text"])
    if isinstance(body.get("text"), str):
        return body["text"]
    return None


# Status HTTP transien yang layak 1x retry (gateway/proxy sementara gagal).
_TRANSIENT_HTTP_STATUSES = frozenset({502, 503, 504})
# Jeda antar upaya retry transien (detik); tepat 1 retry agar total bounded.
_RETRY_BACKOFF_SECONDS = 1.0
_MAX_ATTEMPTS = 2


def _is_transient_error(exc: BaseException) -> bool:
    """True hanya untuk timeout baca/sambung (ConnectTimeout ⊂ TimeoutException)."""
    return isinstance(exc, httpx.TimeoutException)


async def post_chat_completion(
    *,
    api_url: str,
    api_key: str | None,
    model: str,
    messages: list[dict[str, Any]],
    max_tokens: int = 400,
    timeout: float = 20.0,
) -> str | None:
    """POST chat completion dan kembalikan isi teks, atau None bila gagal.

    Tepat 1x retry (backoff 1.0s) HANYA untuk kegagalan transien: timeout
    baca/sambung, HTTP 502/503/504, dan HTTP 400 yang bodinya menyebut
    "unavailable" (upstream flap). HTTP 400/401/403 lain dan error lain
    TIDAK di-retry. Secret tidak pernah dilog (hanya host yang dicatat).
    """
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    # Terima base URL (/v1) atau endpoint lengkap (/chat/completions).
    endpoint = api_url.rstrip("/")
    if endpoint.endswith("/chat/completions"):
        pass
    elif endpoint.endswith("/v1"):
        endpoint += "/chat/completions"
    else:
        endpoint += "/v1/chat/completions"

    base_payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
        "messages": messages,
    }
    # json_object hanya dikirim bila gateway mendukung; sebagian gateway
    # (khususnya proxy kompatibilitas) menolak field ini. Kita kirim, dan bila
    # HTTP 400 menyebut response_format, ulang tanpa field tersebut.
    base_payload["response_format"] = {"type": "json_object"}

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
            for attempt in range(1, _MAX_ATTEMPTS + 1):
                payload = dict(base_payload)
                try:
                    resp = await client.post(endpoint, headers=headers, json=payload)
                except Exception as exc:  # noqa: BLE001 - klasifikasi di bawah
                    if _is_transient_error(exc) and attempt < _MAX_ATTEMPTS:
                        logger.warning(
                            "vision gateway %s (%s) — retry %d/%d dalam %.0fs",
                            type(exc).__name__,
                            _safe_host(api_url),
                            attempt + 1,
                            _MAX_ATTEMPTS,
                            _RETRY_BACKOFF_SECONDS,
                        )
                        await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
                        continue
                    if isinstance(exc, (httpx.TimeoutException, httpx.HTTPError, ValueError)):
                        logger.warning(
                            "vision gateway gagal (%s: %s) — turun ke fallback",
                            type(exc).__name__,
                            _safe_host(api_url),
                        )
                        return None
                    logger.exception("vision gateway error tak terduga — turun ke fallback")
                    return None
                if resp.status_code == 400 and "response_format" in resp.text:
                    payload.pop("response_format", None)
                    try:
                        resp = await client.post(endpoint, headers=headers, json=payload)
                    except Exception as exc:  # noqa: BLE001 - sama: transien boleh retry
                        if _is_transient_error(exc) and attempt < _MAX_ATTEMPTS:
                            logger.warning(
                                "vision gateway %s (%s) — retry %d/%d dalam %.0fs",
                                type(exc).__name__,
                                _safe_host(api_url),
                                attempt + 1,
                                _MAX_ATTEMPTS,
                                _RETRY_BACKOFF_SECONDS,
                            )
                            await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
                            continue
                        logger.warning(
                            "vision gateway gagal (%s: %s) — turun ke fallback",
                            type(exc).__name__,
                            _safe_host(api_url),
                        )
                        return None
                if (
                    resp.status_code == 400
                    and "unavailable" in (resp.text or "").lower()
                    and attempt < _MAX_ATTEMPTS
                ):
                    # 400-unavailable = upstream sedang flap (terbukti live:
                    # "Model is unavailable" lalu pulih hitungan menit) —
                    # satu-satunya 400 yang layak retry; 400/401/403 lain
                    # tetap fail-fast di bawah.
                    logger.warning(
                        "vision gateway HTTP 400 unavailable (%s) — retry %d/%d dalam %.0fs",
                        _safe_host(api_url),
                        attempt + 1,
                        _MAX_ATTEMPTS,
                        _RETRY_BACKOFF_SECONDS,
                    )
                    await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
                    continue
                if resp.status_code in _TRANSIENT_HTTP_STATUSES and attempt < _MAX_ATTEMPTS:
                    logger.warning(
                        "vision gateway HTTP %s (%s) — retry %d/%d dalam %.0fs",
                        resp.status_code,
                        _safe_host(api_url),
                        attempt + 1,
                        _MAX_ATTEMPTS,
                        _RETRY_BACKOFF_SECONDS,
                    )
                    await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
                    continue
                if resp.status_code != 200:
                    logger.warning(
                        "vision gateway HTTP %s (%s) — turun ke fallback",
                        resp.status_code,
                        _safe_host(api_url),
                    )
                    return None
                body = resp.json() if _looks_like_json(resp) else None
                if body is None:
                    # 9Router sering mengembalikan SSE meski stream=False.
                    content = _parse_sse(resp.text)
                    if content:
                        return content
                    logger.warning("vision gateway respons bukan JSON/SSE — turun ke fallback")
                    return None
                content = _extract_content(body if isinstance(body, dict) else {})
                if not content:
                    logger.warning("vision gateway respons tanpa content — turun ke fallback")
                    return None
                return content
    except Exception:  # noqa: BLE001 - classifier TIDAK BOLEH gagal total
        logger.exception("vision gateway error tak terduga — turun ke fallback")
        return None
    return None


def _safe_host(url: str) -> str:
    try:
        from urllib.parse import urlparse

        return urlparse(url).netloc or "<invalid>"
    except Exception:  # noqa: BLE001
        return "<invalid>"