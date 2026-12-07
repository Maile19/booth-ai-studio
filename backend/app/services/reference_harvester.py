"""Pengambilan referensi visual ke tabel kanonik `curated_references`.

Satu-satunya tempat penulisan referensi adalah `CuratedReference`. Tidak ada
lagi tulisan ke `reference_images` (tabel legacy), sehingga hasil harvest langsung
terbaca oleh GET /api/references dan ikut menghitung approved_count di taxonomy.

Fungsi dibagi menjadi:
  * `harvest_by_keyword`  -> DuckDuckGo + unduh + proses + klasifikasi.
  * `ingest_url`          -> unduh URL tunggal + proses + klasifikasi.
  * `store_uploaded_image`-> upload multipart (bukan jalur HTTP) + proses/klasifikasi.

Semua jalur memakai sesi DB fresh per kandidat, sehingga aman dipanggil dari
background task setelah request utama sudah melepaskan sesi miliknya.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

try:  # `ddgs` adalah paket penerus; dukungan `duckduckgo_search` lama tetap diakses.
    from ddgs import DDGS  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - bergantung lingkungan
    try:
        from duckduckgo_search import DDGS  # type: ignore[no-redef]
    except ImportError:
        DDGS = None  # type: ignore[assignment]

from sqlalchemy import func, or_, select

from app.core.config import settings
from app.db.models import CuratedReference, ReferenceCategory
from app.db.session import AsyncSessionLocal
from app.services.booth_policy import is_exclusion_phrase_hit, normalize_booth_keyword
from app.services.reference_media import REFERENCES_DIR, process_reference_image
from app.services.url_utils import is_safe_url

logger = logging.getLogger("booth.reference_harvester")

# Kategori netral bila taxonomy style masih kosong (mis. DB test minimal).
_FALLBACK_CATEGORY = "minimalist_scandi"

CandidateResult = dict[str, Any]
CandidateCallback = Callable[[CandidateResult], Awaitable[None]]


MIN_UPLOAD_QUALITY = 6.0


async def _default_category_slug(db) -> str:
    """Pilih kategori style aktif pertama, atau kategori aktif umum."""
    row = await db.scalar(
        select(ReferenceCategory.slug)
        .where(
            ReferenceCategory.dimension == "style",
            ReferenceCategory.is_active.is_(True),
        )
        .order_by(ReferenceCategory.sort_order)
        .limit(1)
    )
    if row:
        return row
    row = await db.scalar(
        select(ReferenceCategory.slug)
        .where(ReferenceCategory.is_active.is_(True))
        .order_by(ReferenceCategory.sort_order)
        .limit(1)
    )
    return row or _FALLBACK_CATEGORY


async def _resolve_harvest_category(db, style_hint: str | None) -> str:
    """Gunakan style_hint bila valid sebagai style aktif; fallback default."""
    if style_hint:
        row = await db.scalar(
            select(ReferenceCategory.slug)
            .where(
                ReferenceCategory.slug == style_hint,
                ReferenceCategory.dimension == "style",
                ReferenceCategory.is_active.is_(True),
            )
            .limit(1)
        )
        if row:
            return row
    return await _default_category_slug(db)


def enrich_search_query(keyword: str) -> str:
    """Tambah konteks booth ke query pencarian (idempoten, tanpa bias sudut).

    Sudut kamera apa pun diterima katalog; hanya konteks booth yang
    dinormalisasi via `normalize_booth_keyword`. Berlaku untuk
    harvest-all-styles maupun keyword harvester karena keduanya lewat
    `harvest_by_keyword`.
    """
    return normalize_booth_keyword(keyword)


def _search_images(keyword: str, count: int) -> list[dict[str, Any]]:
    """Wrapper kompatibel API `ddgs` baru (query) dan lama (keywords)."""
    if DDGS is None:
        raise RuntimeError("paket ddgs/duckduckgo_search belum terpasang; tidak bisa harvest")
    with DDGS() as ddgs:
        try:
            return list(ddgs.images(query=keyword, max_results=count))
        except TypeError:  # API lama
            return list(ddgs.images(keywords=keyword, max_results=count))


def _safe_filename(source_url: str) -> str:
    """Nama file aman untuk proses gambar; ekstensi dari URL bila tersedia."""
    path = Path(urlparse(source_url).path)
    stem = Path(path.name).stem or "reference"
    suffix = Path(path.name).suffix or ".jpg"
    stem = "".join(ch for ch in stem if ch.isalnum() or ch in "-_")[:80] or "reference"
    return f"{stem}{suffix}"


async def _cleanup_rejected_media(meta: dict[str, Any]) -> None:
    """Hapus WebP full/thumb yang baru disimpan bila tidak dipakai baris lain.

    Dipanggil saat gate booth menolak: file sudah ditulis oleh
    `process_reference_image` tetapi baris tidak pernah di-insert, jadi file
    harus dibersihkan agar tidak menjadi orphan. Hash berbasis sha256 bisa
    berimpak dengan baris lain, sehingga pemakaian bersama dicek dulu.
    """
    urls = [url for url in (meta.get("local_image_url"), meta.get("thumbnail_url")) if url]
    if not urls:
        return
    try:
        async with AsyncSessionLocal() as db:
            used = await db.scalar(
                select(func.count(CuratedReference.id)).where(
                    or_(
                        CuratedReference.image_url.in_(urls),
                        CuratedReference.thumbnail_url.in_(urls),
                    )
                )
            )
            if used:
                return
    except Exception:  # noqa: BLE001 - pembersihan tidak boleh menggagalkan penolakan
        logger.exception("gagal memeriksa pemakaian media penolakan")
        return
    root = REFERENCES_DIR.parent.resolve()
    for url in urls:
        key = url[len("/media/") :] if url.startswith("/media/") else url.lstrip("/")
        try:
            target = (root / key).resolve()
            if target != root and root in target.parents and target.is_file():
                target.unlink()
        except OSError:
            logger.warning("gagal menghapus media ditolak %s", url)


async def _store_reference(
    *,
    data: bytes,
    filename: str,
    source_url: str | None = None,
    caption: str | None = None,
    auto_approve: bool = True,
    auto_classify: bool = True,
    style_hint: str | None = None,
    apply_quality_threshold: bool = False,
    pending_on_gateway_outage: bool = False,
    on_candidate: CandidateCallback | None = None,
) -> CandidateResult:
    """Validasi/optimasi gambar, gate booth, duplikat, insert, klasifikasi.

    Mengembalikan dict:
      {"kind": "created"|"duplicate"|"pending_unverified"|"fail_open_approved",
       "id": ..., "status": ...}
    Bila gateway Vision mati dan `vision_fail_open_on_outage=True` (default),
    kandidat diloloskan sebagai `fail_open_approved` (approved + tag
    `vision_bypassed`, klasifikasi dilewati). Bila flag mati: upload manual
    menjadi `pending_unverified`, harvest/URL melempar `GatewayUnavailableError`.
    Vonis model non-booth SELALU melempar `NonBoothError` (baris tidak pernah
    di-insert, file dibersihkan). Validasi media lokal (resolusi/aspek),
    dedup, dan pre-filter selalu aktif.
    """
    meta = process_reference_image(data, filename)

    # Gate booth pameran (satu-satunya gate; sudut kamera bebas).
    from app.services.reference_classifier import (
        FAIL_OPEN_LOG_PREFIX,
        GatewayUnavailableError,
        NonBoothError,
        check_booth_only,
    )

    fail_open = bool(getattr(settings, "vision_fail_open_on_outage", True))
    viewpoint = await check_booth_only(data)
    unverified_warning: str | None = None
    fail_open_admission = False
    if not viewpoint.get("is_exhibition_booth"):
        if not viewpoint.get("gateway_unavailable"):
            # Vonis model eksplisit: SELALU tolak, bahkan saat fail-open aktif.
            await _cleanup_rejected_media(meta)
            raise NonBoothError(viewpoint)
        if fail_open:
            # Fail-open: gateway mati BUKAN vonis non-booth — kandidat
            # diloloskan ke katalog (file dipertahankan, ditandai).
            fail_open_admission = True
            logger.info(
                "vision.fail_open_admitted %s (gateway Vision tak terjangkau)", filename
            )
        elif pending_on_gateway_outage:
            # Perilaku ketat lama (flag mati): upload manual pending.
            unverified_warning = (
                "Layanan verifikasi Vision sedang tidak terjangkau — "
                "gambar disimpan sebagai pending untuk tinjauan admin"
            )
            logger.warning("gate booth tak-dapat-menilai; simpan pending %s", filename)
        else:
            await _cleanup_rejected_media(meta)
            raise GatewayUnavailableError(viewpoint)

    image_url = meta["local_image_url"]
    thumbnail_url = meta.get("thumbnail_url") or image_url
    resolution = (
        f'{meta.get("width")}x{meta.get("height")}'
        if meta.get("width") and meta.get("height")
        else None
    )
    domain = urlparse(source_url).netloc if source_url else None

    async with AsyncSessionLocal() as db:
        conditions = [CuratedReference.phash == meta.get("phash")]
        if source_url:
            conditions.append(CuratedReference.source_url == source_url)
        existing = await db.scalar(select(CuratedReference).where(or_(*conditions)))
        if existing is not None:
            result: CandidateResult = {
                "kind": "duplicate",
                "id": existing.id,
                "status": existing.status,
            }
        else:
            category_slug = await _resolve_harvest_category(db, style_hint)
            if fail_open_admission:
                # Fail-open: langsung approved KECUALI admin eksplisit minta review.
                insert_status = "approved" if auto_approve else "pending"
                tags = [category_slug, "vision_bypassed"]
            else:
                insert_status = (
                    "pending"
                    if unverified_warning is not None
                    else ("approved" if auto_approve else "pending")
                )
                tags = [category_slug]
            ref = CuratedReference(
                source_url=source_url,
                image_url=image_url,
                thumbnail_url=thumbnail_url,
                category_slug=category_slug,
                style_tags=json.dumps(tags),
                color_palette="[]",
                resolution=resolution,
                caption_text=caption or source_url or filename,
                status=insert_status,
                used_for_training=False,
                phash=meta.get("phash"),
                source_domain=domain,
                primary_style_slug=category_slug,
                category_slugs=json.dumps([category_slug]),
                prompt_blueprint=None,
                lighting_profile=None,
                quality_score=None,
            )
            db.add(ref)
            await db.commit()
            await db.refresh(ref)

            # Klasifikasi Vision dilewati saat gateway mati (pasti gagal juga);
            # fail-open juga melewati demosi kualitas (langsung approved).
            if auto_classify and unverified_warning is None and not fail_open_admission:
                try:
                    # Import defer: menghindari siklus modul saat startup.
                    from app.services.reference_classifier import classify_reference

                    await classify_reference(ref.id, db)
                    # auto_approve=False wajib tetap pending meski vision valid.
                    if not auto_approve:
                        ref.status = "pending"
                    elif (
                        apply_quality_threshold
                        and ref.quality_score is not None
                        and float(ref.quality_score) < MIN_UPLOAD_QUALITY
                    ):
                        # Auto-approve tidak boleh meneruskan kualitas di bawah
                        # ambilan; sisakan untuk review manual.
                        ref.status = "pending"
                    await db.commit()
                    await db.refresh(ref)
                except Exception:  # noqa: BLE001 - klasifikasi tidak boleh gagal total
                    logger.exception("classify pasca-simpan gagal untuk %s", ref.id)

            if fail_open_admission:
                result = {
                    "kind": "fail_open_approved",
                    "id": ref.id,
                    "status": ref.status,
                    "warning": (
                        "Disetujui tanpa verifikasi Vision (gateway tak terjangkau)"
                    ),
                    # Marker info (BUKAN error) untuk counter job terpisah.
                    "error": (
                        f"{FAIL_OPEN_LOG_PREFIX} diloloskan tanpa verifikasi Vision"
                    ),
                }
            elif unverified_warning is not None:
                result = {
                    "kind": "pending_unverified",
                    "id": ref.id,
                    "status": ref.status,
                    "warning": unverified_warning,
                }
            else:
                result = {
                    "kind": "created",
                    "id": ref.id,
                    "status": ref.status,
                }

    if on_candidate is not None:
        try:
            await on_candidate(result)
        except Exception:  # noqa: BLE001 - callback job tidak boleh gagal total
            logger.exception("gagal memanggil callback kandidat untuk %s", result.get("id"))
    return result


async def harvest_by_keyword(
    keyword: str,
    count: int = 5,
    *,
    auto_approve: bool = True,
    auto_classify: bool = False,
    style_hint: str | None = None,
    on_candidate: CandidateCallback | None = None,
) -> list[str]:
    """Unduh, olah, dan simpan referensi ke `curated_references`.

    auto_approve=True (default) membuat hasil harvest langsung muncul di galeri
    publik dan menaikkan approved_count. Set False bila admin ingin mereview
    dulu (status pending). auto_classify=True memanggil classifier Vision untuk
    mengisi taxonomy/lights/quality setelah insert.

    `on_candidate` dipanggil tepat sekali per hasil (created/duplicate/failed/
    rejected_non_booth) agar pemanggil (job runner) bisa menaikkan counter
    secara inline. Berkas yang ditolak gate tidak di-insert dan file
    pemrosesannya dibersihkan.
    """
    from app.services.reference_classifier import (
        GATEWAY_UNAVAILABLE_LOG_PREFIX,
        NON_BOOTH_LOG_PREFIX,
        GatewayUnavailableError,
        NonBoothError,
    )

    # Overscan: gate booth menolak sebagian kandidat, jadi ambil cadangan
    # agar target `count` tetap tercapai bila kandidat valid ada.
    fetch_count = max(count, min(count * 2, 100))
    results: list[str] = []
    try:
        rows = _search_images(enrich_search_query(keyword), fetch_count)
    except Exception as exc:  # noqa: BLE001 - keyword satu gagal tidak membatalkan job
        logger.warning("gagal pencarian DuckDuckGo untuk %r: %s", keyword, exc)
        if on_candidate is not None:
            await on_candidate(
                {"kind": "failed", "error": f"pencarian gagal: {exc}"[:500]}
            )
        return results

    created = 0
    for row in rows:
        if created >= count:
            break
        img_url = row.get("image") or row.get("thumbnail") or row.get("url")
        if not img_url:
            if on_candidate is not None:
                await on_candidate({"kind": "failed", "error": "hasil tanpa URL gambar"})
            continue
        # Pre-filter metadata deterministik: frasa pengecualian pada judul/URL
        # kandidat ditolak sebelum unduh & panggil Vision (hemat fail/time).
        hit = is_exclusion_phrase_hit(row.get("title")) or is_exclusion_phrase_hit(img_url)
        if hit:
            message = (
                f"Ditolak: kandidat non-booth terdeteksi metadata (frasa: {hit}). "
                "Hanya booth pameran yang diterima."
            )
            logger.info("harvest pre-filter non-booth untuk %s (%s)", img_url, hit)
            if on_candidate is not None:
                await on_candidate(
                    {
                        "kind": "rejected_non_booth",
                        "error": f"{NON_BOOTH_LOG_PREFIX} {message}"[:500],
                    }
                )
            continue
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                resp = await client.get(img_url)
                resp.raise_for_status()
                data = resp.content
            result = await _store_reference(
                data=data,
                filename=_safe_filename(img_url),
                source_url=img_url,
                caption=keyword,
                auto_approve=auto_approve,
                auto_classify=auto_classify,
                style_hint=style_hint,
                on_candidate=on_candidate,
            )
            if result["kind"] in ("created", "fail_open_approved"):
                created += 1
                results.append(str(result["id"]))
        except GatewayUnavailableError as exc:
            # Gangguan gateway = failed retryable; JANGAN cemari counter non-booth.
            logger.info("harvest tertunda (gateway Vision gagal) untuk %s: %s", img_url, exc)
            if on_candidate is not None:
                await on_candidate(
                    {
                        "kind": "failed",
                        "error": f"{GATEWAY_UNAVAILABLE_LOG_PREFIX} {exc}"[:500],
                    }
                )
        except NonBoothError as exc:
            logger.info("harvest ditolak gate booth untuk %s: %s", img_url, exc)
            if on_candidate is not None:
                await on_candidate(
                    {
                        "kind": "rejected_non_booth",
                        "error": f"{NON_BOOTH_LOG_PREFIX} {exc}"[:500],
                    }
                )
        except Exception as exc:  # noqa: BLE001 - lanjut ke result berikutnya
            logger.warning("gagal harvest %s: %s", img_url, exc)
            if on_candidate is not None:
                await on_candidate({"kind": "failed", "error": str(exc)[:500]})

    return results


async def ingest_url(
    url: str,
    *,
    auto_approve: bool = True,
    auto_classify: bool = True,
    on_candidate: CandidateCallback | None = None,
) -> CandidateResult:
    """Unduh satu URL, gate booth, proses, klasifikasi, simpan."""
    from app.services.reference_classifier import (
        GATEWAY_UNAVAILABLE_LOG_PREFIX,
        NON_BOOTH_LOG_PREFIX,
        GatewayUnavailableError,
        NonBoothError,
    )

    try:
        if not await is_safe_url(url):
            raise ValueError("URL tidak aman (private/local/protocol tidak didukung)")
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.content
        if not data:
            raise ValueError("respons kosong")
        return await _store_reference(
            data=data,
            filename=_safe_filename(url),
            source_url=url,
            caption=url,
            auto_approve=auto_approve,
            auto_classify=auto_classify,
            on_candidate=on_candidate,
        )
    except GatewayUnavailableError as exc:
        logger.info("ingest URL tertunda (gateway Vision gagal) %s: %s", url, exc)
        result: CandidateResult = {
            "kind": "failed",
            "error": f"{GATEWAY_UNAVAILABLE_LOG_PREFIX} {exc}"[:500],
        }
        if on_candidate is not None:
            try:
                await on_candidate(result)
            except Exception:  # noqa: BLE001
                logger.exception("gagal callback kandidat URL %s", url)
        return result
    except NonBoothError as exc:
        logger.info("ingest URL ditolak gate booth %s: %s", url, exc)
        result = {
            "kind": "rejected_non_booth",
            "error": f"{NON_BOOTH_LOG_PREFIX} {exc}"[:500],
        }
        if on_candidate is not None:
            try:
                await on_candidate(result)
            except Exception:  # noqa: BLE001
                logger.exception("gagal callback kandidat URL %s", url)
        return result
    except Exception as exc:  # noqa: BLE001 - satu URL gagal tidak membatalkan job
        logger.warning("gagal ingest URL %s: %s", url, exc)
        result: CandidateResult = {"kind": "failed", "error": str(exc)[:500]}
        if on_candidate is not None:
            try:
                await on_candidate(result)
            except Exception:  # noqa: BLE001
                logger.exception("gagal callback kandidat URL %s", url)
        return result


async def store_uploaded_image(
    data: bytes,
    filename: str,
    *,
    auto_approve: bool = True,
    auto_classify: bool = True,
) -> CandidateResult:
    """Jalur upload multipart: proses + klasifikasi tanpa jalur HTTP.

    Otomatis memakai ambil kualitas (6/10): auto-approve tidak akan langsung
    memublikasikan gambar bermutasi/rendah kualitas. Bila Vision tak
    terjangkau dan fail-open aktif (default): gambar diloloskan
    `fail_open_approved`; bila flag mati: `pending_unverified` untuk
    tinjauan admin (BUKAN ditolak) — hanya vonis model non-booth yang
    melempar `NonBoothError`.
    """
    return await _store_reference(
        data=data,
        filename=filename,
        source_url=None,
        caption=Path(filename).stem,
        auto_approve=auto_approve,
        auto_classify=auto_classify,
        apply_quality_threshold=True,
        pending_on_gateway_outage=True,
    )