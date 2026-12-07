"""Klasifikasi referensi ke taxonomy multi-dimensi + gate booth pameran.

Bekerja eksklusif pada `CuratedReference` (tabel kanonik). Gateway Vision dikelola
satunya di `services/vision_gateway.py`, jadi respons 9Router berupa SSE, 400
(response_format tidak didukung), timeout, atau error jaringan semuanya turun ke
"tidak diproses" tanpa mengganti status referensi dan tanpa crash.

Gate booth (`check_booth_only`) adalah satu-satunya pintu validasi sebelum gambar
masuk katalog: sudut kamera apa pun (depan, samping, tiga-perempat) diterima
selama gambar benar-benar booth pameran exhibition/trade show — termasuk booth
KOSONG tanpa furnitur, booth basic/minimalis/shell-scheme, dan render 3D
studio yang bersih. Hasil gate terpilah tegas: vonis model
`is_exhibition_booth=false` = non-booth sejati (ditolak), sedangkan kegagalan
gateway (timeout/5xx/tak-terparse/tak-terkonfigurasi) = `gateway_unavailable`
(retryable, TIDAK dihitung sebagai non-booth); unit test dapat mem-mock
fungsi ini.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select

from app.core.config import settings
from app.db.models import CuratedReference, ReferenceCategory
from app.services.vision_gateway import post_chat_completion, resolve_vision_config

logger = logging.getLogger("booth.reference_classifier")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_WEBP_MAGIC = b"RIFF"


def _extract_json(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) >= 2:
            text = parts[1]
            if text.startswith("json"):
                text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _json_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return [value] if value else []
        return [str(v) for v in parsed if v] if isinstance(parsed, list) else ([parsed] if parsed else [])
    return [str(value)]


def _image_mime(data: bytes) -> str:
    if data.startswith(_PNG_MAGIC):
        return "image/png"
    if data.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(_WEBP_MAGIC) and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"


def _data_uri(data: bytes) -> str:
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{_image_mime(data)};base64,{encoded}"


async def _load_image_bytes(image_url: str | None) -> bytes | None:
    """Muat gambar dari URL http(s) atau path lokal /media/...."""
    if not image_url:
        return None
    try:
        if image_url.startswith(("http://", "https://")):
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                resp = await client.get(image_url)
                resp.raise_for_status()
                return resp.content

        path = Path(image_url)
        if path.is_file():
            return path.read_bytes()

        # URL rute aplikasi /media/... -> root storage lokal.
        if image_url.startswith("/media/"):
            root = Path(settings.storage_local_root).resolve()
            candidate = root / image_url[len("/media/") :]
            if candidate.is_file():
                return candidate.read_bytes()
    except Exception:  # noqa: BLE001 - klasifikasi boleh dilanjutkan tanpa gambar
        logger.warning("gagal memuat gambar referensi %s", image_url, exc_info=True)
    return None


def _build_prompt(categories: list[ReferenceCategory]) -> str:
    taxonomy = json.dumps(
        [{"dimension": c.dimension, "slug": c.slug, "name": c.name} for c in categories],
        ensure_ascii=False,
    )
    return (
        "Analisis foto ini: tentukan apakah gambar menunjukkan booth pameran "
        "exhibition/trade show, lalu klasifikasikan ke taxonomy berikut. "
        f"Taxonomy: {taxonomy}\n\n"
        "Kembalikan SELURUH jawaban sebagai satu objek JSON:\n"
        "{\n"
        '  "is_valid_booth": true,\n'
        '  "is_exhibition_booth": true,\n'
        '  "rejection_reason": null,\n'
        '  "quality_score": 8.0,\n'
        '  "primary_style_slug": "<slug style>",\n'
        '  "category_slugs": ["<slug style>", "<slug layout>", "<slug structure>", "<slug industry>", "<slug size>"],\n'
        '  "prompt_blueprint": "<deskripsi blueprint visual singkat>",\n'
        '  "lighting_profile": "<profile pencahayaan>"\n'
        "}\n"
        "Hanya sertakan slug yang benar-benar ada di taxonomy. "
        + _HARD_REJECTION_RULES + " " + _PASS_RULES + " "
        + _ACCEPT_EMPTY_BASIC_RULES + " "
        "Jika gambar bukan booth/referensi yang valid — termasuk seluruh kelas "
        "non-booth di atas — isi is_valid_booth=false, is_exhibition_booth=false "
        "dan rejection_reason. Foto rumah/fasad/interior yang tampak seperti "
        "booth tetap BUKAN booth pameran."
    )


async def classify_reference(ref_id: str, db) -> dict[str, Any] | None:
    """Klasifikasikan satu CuratedReference dan perbarui metadata-nya.

    Mengembalikan hasil bila gateway merespons, atau None bila tidak ada gambar/
    gateway/gagal parse — dalam kasus itu status TIDAK diubah (aman untuk baris
    pending maupun approved).
    """
    ref = await db.scalar(select(CuratedReference).where(CuratedReference.id == ref_id))
    if ref is None:
        return None

    try:
        categories = (
            await db.scalars(
                select(ReferenceCategory).where(ReferenceCategory.is_active.is_(True))
            )
        ).all()
        if not categories:
            logger.warning("taxonomy referensi kosong; lewati klasifikasi %s", ref_id)
            return None

        valid_slugs = {c.slug for c in categories}
        config = resolve_vision_config()
        if config is None:
            logger.warning("vision gateway tidak dikonfigurasi; lewati klasifikasi %s", ref_id)
            return None
        api_url, api_key, model, timeout = config

        content: list[dict[str, Any]] = [
            {"type": "text", "text": _build_prompt(categories)}
        ]
        image_bytes = await _load_image_bytes(ref.image_url)
        if image_bytes:
            content.append(
                {"type": "image_url", "image_url": {"url": _data_uri(image_bytes)}}
            )

        raw = await post_chat_completion(
            api_url=api_url,
            api_key=api_key,
            model=model,
            messages=[{"role": "user", "content": content}],
            max_tokens=900,
            timeout=timeout,
        )
        data = _extract_json(raw)
        if data is None:
            if raw is None:
                logger.warning(
                    "klasifikasi %s dilewati: gateway Vision tidak merespons", ref_id
                )
            else:
                logger.warning("respons klasifikasi tidak valid JSON untuk %s", ref_id)
            return None

        requested: list[str] = []
        for slug in data.get("category_slugs") or []:
            if isinstance(slug, str) and slug in valid_slugs and slug not in requested:
                requested.append(slug)

        primary = data.get("primary_style_slug")
        if primary not in valid_slugs:
            primary = next((s for s in requested if s in valid_slugs), None)
        if primary is None and ref.category_slug in valid_slugs:
            primary = ref.category_slug

        all_slugs: list[str] = []
        for slug in [primary, *requested, ref.category_slug]:
            if slug and slug in valid_slugs and slug not in all_slugs:
                all_slugs.append(slug)

        if primary:
            ref.category_slug = primary
            ref.primary_style_slug = primary
        if all_slugs:
            ref.category_slugs = json.dumps(all_slugs)

        existing_tags = _json_list(ref.style_tags)
        merged_tags = list(dict.fromkeys([*existing_tags, *all_slugs]))
        ref.style_tags = json.dumps(merged_tags)

        if data.get("prompt_blueprint"):
            ref.prompt_blueprint = str(data["prompt_blueprint"])
        if data.get("lighting_profile"):
            ref.lighting_profile = str(data["lighting_profile"])

        raw_score = data.get("quality_score")
        if raw_score is not None:
            try:
                score = float(raw_score)
                ref.quality_score = round(max(0.0, min(10.0, score)), 2)
            except (TypeError, ValueError):
                pass

        valid_flag = data.get("is_valid_booth", True)
        if isinstance(valid_flag, str):
            valid_flag = valid_flag.strip().lower() in {"1", "true", "yes", "y", "ok"}
        # Konsistensi tombol re-classify: non-booth menurut classifier = rejected.
        # Absennya field (model lama) tidak mengubah perilaku lama (valid saja).
        booth_flag = data.get("is_exhibition_booth", True)
        if isinstance(booth_flag, str):
            booth_flag = booth_flag.strip().lower() in {"1", "true", "yes", "y", "ok"}
        if booth_flag is False:
            valid_flag = False
        ref.status = "approved" if valid_flag else "rejected"

        await db.commit()
        await db.refresh(ref)
        return {
            "is_valid_booth": bool(valid_flag),
            "is_exhibition_booth": bool(booth_flag) if "is_exhibition_booth" in data else None,
            "quality_score": ref.quality_score,
            "primary_style_slug": ref.primary_style_slug,
            "category_slugs": all_slugs,
            "prompt_blueprint": ref.prompt_blueprint,
            "lighting_profile": ref.lighting_profile,
            "status": ref.status,
        }
    except Exception:  # noqa: BLE001 - classifier tidak boleh gagal total
        logger.exception("klasifikasi referensi %s gagal", ref_id)
        return None


# --------------------------------------------------------------------------- #
# Gate booth pameran (booth-only) — satu-satunya pintu validasi katalog      #
# --------------------------------------------------------------------------- #

# Marker penolakan di error_log agar job runner & frontend bisa menghitungnya.
NON_BOOTH_LOG_PREFIX = "[non_booth]"
# Marker gangguan gateway (retryable); SENGAJA berbeda agar tidak mencemari
# counter non-booth.
GATEWAY_UNAVAILABLE_LOG_PREFIX = "[gateway_unavailable]"
# Marker admisi fail-open (info, BUKAN error): kandidat diloloskan tanpa
# verifikasi Vision saat gateway mati; dihitung terpisah di job dict.
FAIL_OPEN_LOG_PREFIX = "[fail_open_unverified]"


class NonBoothError(ValueError):
    """Gambar ditolak karena bukan booth pameran; `viewpoint` membawa metadata."""

    def __init__(self, viewpoint: dict[str, Any]):
        self.viewpoint = viewpoint
        super().__init__(str(viewpoint.get("rejection_reason") or "Bukan booth pameran"))


class GatewayUnavailableError(ValueError):
    """Verifikasi booth tak dapat berjalan karena gateway Vision gagal.

    Berbeda dari `NonBoothError`: gambar BELUM dinilai (bukan vonis
    non-booth), sehingga pemanggil boleh menunda (pending) atau mencatat
    `failed` retryable — tidak pernah `rejected_non_booth`.
    """

    def __init__(self, viewpoint: dict[str, Any]):
        self.viewpoint = viewpoint
        super().__init__(
            str(
                viewpoint.get("rejection_reason")
                or "Layanan verifikasi Vision tidak terjangkau"
            )
        )


def _clamp_confidence(raw: Any) -> float:
    try:
        return round(max(0.0, min(1.0, float(raw))), 2)
    except (TypeError, ValueError):
        return 0.0


def _booth_rejection_reason(confidence: float) -> str:
    return (
        "Ditolak: gambar bukan booth pameran "
        f"(is_exhibition_booth=false, confidence {confidence:.2f}). "
        "Hanya booth pameran exhibition/trade-show yang diterima."
    )


# Aturan keras non-booth untuk prompt Vision (anti-halusinasi): model DILARANG
# menutupinya dengan label "booth" bila gambar jelas bukan booth pameran.
_HARD_REJECTION_RULES = (
    "HARD REJECTION RULES — langsung tolak (is_exhibition_booth=false) dan DILARANG "
    "menyebutnya \"porch-style exhibition booth\" atau \"exhibition booth\" bila gambar "
    "menampilkan: (1) pintu depan, teras/veranda, halaman rumah tinggal, villa, atau "
    "kabin; (2) fasad gedung permanen, ruko pinggir jalan, trotoar, atau area parkir; "
    "(3) interior ruangan permanen (ruang tamu, kantor, lobi hotel, restoran); "
    "(4) homonim booth non-pameran (phone/diner/toll/ticket/guard/DJ/vocal/shower "
    "booth) atau panggung wedding/ulang tahun; (5) diagram isometric/floorplan/CAD, "
    "kolase, atau furnitur tunggal tanpa arsitektur booth."
)

_PASS_RULES = (
    "SYARAT LOLOS (is_exhibition_booth=true): wajib terlihat struktur booth pameran "
    "temporer/modular, stand expo, paviliun, atau kios pop-up mal dengan penanda jelas "
    "(fascia/header booth, backdrop partisi, counter/pedestal pajangan, pencahayaan "
    "expo, atau latar hall konvensi/atrium mal)."
)

# Aturan TERIMA eksplisit agar booth kosong/basic/render tidak ditolak keliru.
# Kekosongan isi, kesederhanaan struktur, atau latar studio BUKAN alasan tolak.
_ACCEPT_EMPTY_BASIC_RULES = (
    "ATURAN TERIMA TAMBAHAN — tetap tetapkan is_exhibition_booth=true untuk: "
    "(1) booth pameran KOSONG/tanpa furnitur: lantai/karpet bersih, dinding/"
    "backdrop polos, tanpa meja, kursi, counter, produk, orang, logo, atau teks; "
    "(2) booth BASIC/minimalis/shell-scheme modular: kotak partisi sederhana "
    "(2-dinding corner atau 3-dinding inline), backdrop + platform/karpet "
    "sederhana, fascia polos atau pencahayaan minim tanpa truss/dekorasi berat; "
    "(3) render arsitektur 3D booth yang bersih atau potongan studio di atas "
    "latar putih/abu-abu/netral polos, walau hall pameran tidak terlihat."
)


def _build_booth_prompt() -> str:
    return (
        "Analisis foto ini dan nilai apakah gambar menunjukkan booth pameran "
        "exhibition/trade show (is_exhibition_booth). Sudut kamera apa pun "
        "(depan, samping, tiga-perempat) BOLEH lolos selama itu booth pameran.\n"
        "Kembalikan SELURUH jawaban sebagai satu objek JSON:\n"
        "{\n"
        '  "is_exhibition_booth": true,\n'
        '  "booth_confidence": 0.9,\n'
        '  "rejection_reason": null\n'
        "}\n"
        "is_exhibition_booth hanya true bila syarat lolos booth terpenuhi. "
        + _HARD_REJECTION_RULES + " " + _PASS_RULES + " "
        + _ACCEPT_EMPTY_BASIC_RULES + " "
        + "booth_confidence adalah angka 0.0-1.0 untuk keyakinan penilaian."
    )


async def check_booth_only(image_bytes: bytes | None) -> dict[str, Any]:
    """Gate booth pameran: lolos bila `is_exhibition_booth` true (sudut bebas).

    Tiga hasil terpilah tegas (kunci `gateway_unavailable`):
      * vonis model true  -> PASS (`gateway_unavailable=False`);
      * vonis model false -> non-booth sejati (`gateway_unavailable=False`);
      * gateway gagal (tak-terkonfigurasi/timeout/5xx/tak-terparse) ->
        `gateway_unavailable=True` (retryable; BUKAN vonis non-booth).
    Unit test mem-mock fungsi ini.
    """
    unavailable = {
        "is_exhibition_booth": False,
        "booth_confidence": 0.0,
        "gateway_unavailable": True,
        "rejection_reason": (
            "Layanan verifikasi Vision sedang tidak terjangkau "
            "(gateway Vision gagal). Silakan coba lagi."
        ),
    }
    if not image_bytes:
        return unavailable

    config = resolve_vision_config()
    if config is None:
        logger.warning("vision gateway tidak dikonfigurasi; gate booth tak dapat menilai")
        return unavailable
    api_url, api_key, model, timeout = config

    content: list[dict[str, Any]] = [
        {"type": "text", "text": _build_booth_prompt()},
        {"type": "image_url", "image_url": {"url": _data_uri(image_bytes)}},
    ]
    started = time.perf_counter()
    try:
        raw = await post_chat_completion(
            api_url=api_url,
            api_key=api_key,
            model=model,
            messages=[{"role": "user", "content": content}],
            max_tokens=400,
            timeout=timeout,
        )
    except Exception:  # noqa: BLE001 - kegagalan jaringan = tak-dapat-menilai
        logger.exception(
            "gate booth gagal memanggil gateway Vision (%.1fs)",
            time.perf_counter() - started,
        )
        return unavailable
    latency_s = time.perf_counter() - started
    data = _extract_json(raw)
    if data is None:
        logger.warning(
            "gate booth: respons gateway tidak valid JSON — tak-dapat-menilai (%.1fs)",
            latency_s,
        )
        return unavailable

    booth_confidence = _clamp_confidence(data.get("booth_confidence"))
    is_booth = data.get("is_exhibition_booth") is True
    if not is_booth:
        logger.info(
            "gate booth menolak (model=%s, is_exhibition_booth=false, %.2f, %.1fs): %s",
            model,
            booth_confidence,
            latency_s,
            str(data.get("rejection_reason") or "")[:200],
        )
        return {
            "is_exhibition_booth": False,
            "booth_confidence": booth_confidence,
            "gateway_unavailable": False,
            "rejection_reason": _booth_rejection_reason(booth_confidence),
        }
    logger.info(
        "gate booth lolos (model=%s, is_exhibition_booth=true, %.2f, %.1fs)",
        model,
        booth_confidence,
        latency_s,
    )
    return {
        "is_exhibition_booth": True,
        "booth_confidence": booth_confidence,
        "gateway_unavailable": False,
        "rejection_reason": None,
    }