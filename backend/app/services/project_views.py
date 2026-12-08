"""Status 4-view multi-viewport di dalam `Project.canvas_json_state` (JSON blob).

Blob `canvas_json_state` adalah string JSON bebas yang ditulis frontend via
`PUT /projects/{id}/canvas-state` (`{version, placements, ...}`). Modul ini
menambah dua kunci ADITIF tanpa menyentuh kunci lain:

  * `views`: `{"front"|"angle"|"side"|"top": ViewState}` dengan
    `ViewState = {status, base_image_url, prompt, is_master, updated_at}`.
    `status`: `"ready"` (belum render) | `"rendered"`.
  * `spatial_positions`: `{placement_id: {x, y, z}}` — koordinat booth
    ternormalisasi 0..1 (ditulis frontend; backend hanya melestarikannya).

Semua fungsi di sini murni (dict-in/dict-out) agar mudah diuji; route
bertanggung jawab atas commit DB. Tidak ada migrasi skema.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

VIEW_IDS: tuple[str, str, str, str] = ("front", "angle", "side", "top")

VIEW_LABELS_ID: dict[str, str] = {
    "front": "Tampak Depan",
    "angle": "Tampak Sudut",
    "side": "Tampak Samping",
    "top": "Tampak Atas",
}

VIEW_STATUSES: tuple[str, str] = ("ready", "rendered")

# Master default untuk proyek legacy (blob tanpa `views`): mode
# apply-reference default adalah "both" yang menghasilkan tampak depan.
LEGACY_DEFAULT_MASTER = "front"


def utc_now_iso() -> str:
    """Stempel waktu UTC ISO-8601 untuk `ViewState.updated_at`."""
    return datetime.now(timezone.utc).isoformat()


def blank_view() -> dict:
    """Satu `ViewState` kosong (`ready`, tanpa master)."""
    return {
        "status": "ready",
        "base_image_url": None,
        "prompt": "",
        "is_master": False,
        "updated_at": None,
    }


def default_views(
    *,
    master: str | None = None,
    base_image_url: str | None = None,
    updated_at: str | None = None,
) -> dict[str, dict]:
    """Bangun dict `views` lengkap; master opsional langsung `rendered`."""
    views = {view_id: blank_view() for view_id in VIEW_IDS}
    if master is not None:
        if master not in VIEW_IDS:
            raise ValueError(f"view master tidak dikenal: {master!r}")
        views[master] = {
            "status": "rendered",
            "base_image_url": base_image_url,
            "prompt": "",
            "is_master": True,
            "updated_at": updated_at,
        }
    return views


def coerce_views(raw: object) -> dict[str, dict]:
    """Normalisasi nilai `views` arbitrer menjadi dict valid 4 kunci.

    Kunci hilang diisi `blank_view()`; status tak dikenal -> `"ready"`;
    URL non-string -> None; prompt non-string -> "". Tidak pernah raise
    untuk input rusak (fallback aman, bukan crash).
    """
    views = {view_id: blank_view() for view_id in VIEW_IDS}
    if not isinstance(raw, dict):
        return views
    for view_id in VIEW_IDS:
        entry = raw.get(view_id)
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        url = entry.get("base_image_url")
        prompt = entry.get("prompt")
        views[view_id] = {
            "status": status if status in VIEW_STATUSES else "ready",
            "base_image_url": url if isinstance(url, str) and url else None,
            "prompt": prompt if isinstance(prompt, str) else "",
            "is_master": bool(entry.get("is_master")),
            "updated_at": entry.get("updated_at")
            if isinstance(entry.get("updated_at"), str)
            else None,
        }
    # Invarian: maksimal satu master. Bila rusak (dua master), menangkan
    # yang pertama dalam urutan kanonis.
    masters = [vid for vid in VIEW_IDS if views[vid]["is_master"]]
    for extra in masters[1:]:
        views[extra]["is_master"] = False
    return views


def read_blob_dict(raw: str | None) -> dict:
    """Parse blob JSON; None/kosong/rusak -> dict kosong (tanpa raise)."""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def write_views_blob(raw: str | None, views: dict[str, dict]) -> str:
    """Tulis `views` ke dalam blob, MELESTARIKAN semua kunci lain."""
    blob = read_blob_dict(raw)
    blob["views"] = views
    return json.dumps(blob, ensure_ascii=False)


def get_master_view(views: dict[str, dict]) -> str | None:
    """Kembalikan id view master, atau None bila belum ada."""
    for view_id in VIEW_IDS:
        entry = views.get(view_id)
        if isinstance(entry, dict) and entry.get("is_master"):
            return view_id
    return None


def ensure_views_state(
    raw_blob: str | None,
    *,
    base_canvas_url: str | None,
    updated_at: str | None = None,
) -> dict[str, dict]:
    """Ambil `views` valid; sintesis default BILA kunci `views` absen/rusak.

    Kompatibilitas mundur (proyek legacy single-view):
      * `base_canvas_url` terisi -> master `front`, `rendered`, URL = base.
      * tanpa base -> keempat view `ready`, tanpa master.
    Bila kunci `views` SUDAH ada (valid), ia adalah sumber kebenaran dan
    tidak dibangkitkan ulang dari `base_canvas_url`.
    """
    blob = read_blob_dict(raw_blob)
    if "views" in blob:
        return coerce_views(blob.get("views"))
    if base_canvas_url:
        return default_views(
            master=LEGACY_DEFAULT_MASTER,
            base_image_url=base_canvas_url,
            updated_at=updated_at,
        )
    return default_views()


def sync_master_view(
    *,
    master_view: str,
    base_image_url: str,
    updated_at: str | None = None,
) -> dict[str, dict]:
    """Tandai master baru hasil apply-reference; 3 view lain -> `ready`.

    Referensi BARU = booth baru: prompt tersimpan dikosongkan agar catatan
    AI lama tidak menyesatkan; spatial/placements tidak disentuh di sini.
    """
    if master_view not in VIEW_IDS:
        raise ValueError(f"view master tidak dikenal: {master_view!r}")
    fresh = {view_id: blank_view() for view_id in VIEW_IDS}
    fresh[master_view] = {
        "status": "rendered",
        "base_image_url": base_image_url,
        "prompt": "",
        "is_master": True,
        "updated_at": updated_at or utc_now_iso(),
    }
    return fresh


def reset_views_for_raw_reference() -> dict[str, dict]:
    """Reset keempat view -> `ready` (apply tanpa generate, mis. tanpa kunci)."""
    return default_views()


def ordered_rendered_views(views: dict[str, dict]) -> list[str]:
    """View `rendered` ber-URL valid: master dulu, lalu urutan kanonis."""
    rendered = [
        vid
        for vid in VIEW_IDS
        if isinstance(views.get(vid), dict)
        and views[vid].get("status") == "rendered"
        and isinstance(views[vid].get("base_image_url"), str)
        and views[vid]["base_image_url"]
    ]
    master = get_master_view(views)
    if master in rendered:
        rendered.remove(master)
        return [master, *rendered]
    return rendered


def strip_cache_buster(url: str | None) -> str | None:
    """Buang query `?v=...` agar URL view dapat di-resolve ke file lokal."""
    if not url:
        return None
    return url.split("?", 1)[0]
