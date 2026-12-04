"""Generator PDF layout sheet untuk proyek (Tahap 6B).

Gunakan `reportlab.platypus` agar multi-halaman aman untuk canvas padat:
  1. Header & metadata proyek (termasuk preset lighting aktif + parameter).
  2. Preview visual: render terbaru (jika lokal) atau background referensi.
     Gambar di-resize proporsional; tanpa gambar tetap aman (placeholder).
  3. Daftar aset/placement terpasang di kanvas.
  4. Breakdown item Instant RAB + total dalam Rupiah.

Semua path gambar dianggap lokal (aman terhadap SSRF). Gambar tidak ada
atau tidak terbaca -> fallback placeholder, tanpa raise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Iterable, Sequence

from reportlab.platypus import Flowable
from uuid import UUID

from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.core.config import settings
from app.db.models import Project, RenderJob


@dataclass(frozen=True)
class RabLineItem:
    label: str
    subtotal: int


@dataclass(frozen=True)
class PlacementRow:
    placement_id: str
    asset_id: str
    asset_name: str
    asset_category: str
    asset_image_url: str | None
    pos_x_px: float
    pos_y_px: float
    width_px: float
    height_px: float
    z_index: int
    estimated_unit_price: int


@dataclass(frozen=True)
class ProjectPdfData:
    project: Project
    placements: Sequence[PlacementRow] = field(default_factory=tuple)
    rab_lines: Sequence[RabLineItem] = field(default_factory=tuple)
    rab_total: int = 0
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    preview_image_path: str | None = None


def _fmt_rupiah(value: int) -> str:
    return f"Rp {value:,}".replace(",", ".")


def _load_reader(path: str | None) -> ImageReader | None:
    """Baca gambar lokal (path/URL file) -> ImageReader, atau None bila tidak valid."""
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = settings.storage_local_root / candidate
    try:
        if not candidate.is_file():
            return None
        return ImageReader(str(candidate))
    except Exception:  # noqa: BLE001 — gambar rusak/tidak didukung
        return None


def _first_existing(paths: Iterable[str | None]) -> str | None:
    for path in paths:
        if not path:
            continue
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = settings.storage_local_root / candidate
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def resolve_preview_path(render: object | None, reference_image_url: str | None) -> str | None:
    """Pilih preview lokal: render terbaru, lalu referensi (hanya jika path lokal)."""
    if render is not None:
        found = _first_existing(
            [
                getattr(render, "composite_url", None),
                getattr(render, "output_png_url", None),
                getattr(render, "depth_url", None),
                getattr(render, "mask_url", None),
            ]
        )
        if found:
            return found
    return _first_existing([reference_image_url])


def compute_rab(project: Project, placements: Sequence[PlacementRow], pricing: dict[str, int]) -> tuple[list[RabLineItem], int]:
    """Hitung breakdown RAB dengan logika yang sama dengan endpoint /rab."""
    area_m2 = (project.booth_width_cm * project.booth_length_cm) / 10000
    h_m = project.booth_height_cm / 100
    w_m = project.booth_width_cm / 100
    l_m = project.booth_length_cm / 100

    if project.booth_type == "inline":
        wall_m = w_m + 2 * l_m
    elif project.booth_type == "corner":
        wall_m = w_m + l_m
    elif project.booth_type == "peninsula":
        wall_m = w_m
    else:
        wall_m = 0.2 * 2 * (w_m + l_m)
    wall_area = wall_m * h_m

    assets_total = sum(p.estimated_unit_price for p in placements)
    floor_price = pricing.get(f"floor_carpet_m2", 0) * area_m2
    wall_price = pricing.get("wall_m2", 0) * wall_area
    lighting_price = pricing.get(f"lighting_{project.lighting_preset}", 100000)

    lines = [
        RabLineItem("Lantai (carpet)", int(floor_price)),
        RabLineItem("Dinding", int(wall_price)),
        RabLineItem(f"Lighting ({project.lighting_preset})", int(lighting_price)),
        RabLineItem(f"Aset terpasang ({len(placements)})", int(assets_total)),
    ]
    return lines, int(sum(item.subtotal for item in lines))


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "PdfTitle", parent=base["Title"], fontSize=18, leading=22, alignment=TA_LEFT, spaceAfter=2
        ),
        "h2": ParagraphStyle(
            "PdfH2", parent=base["Heading2"], fontSize=12, leading=15, spaceBefore=8, spaceAfter=4
        ),
        "body": ParagraphStyle("PdfBody", parent=base["BodyText"], fontSize=8.5, leading=11),
        "mono": ParagraphStyle(
            "PdfMono", parent=base["BodyText"], fontSize=8, leading=10, fontName="Courier"
        ),
        "center": ParagraphStyle("PdfCenter", parent=base["BodyText"], fontSize=8.5, leading=11, alignment=TA_CENTER),
    }


def _preview_flowable(path: str | None, width_mm: float, styles: dict[str, ParagraphStyle]) -> list:
    """Preview gambar proporsional; fallback placeholder bila tidak ada."""
    width = width_mm * mm
    if not path:
        return [
            Paragraph(
                "<i>Tidak ada preview gambar (belum ada render atau referensi lokal).</i>",
                styles["center"],
            )
        ]
    reader = _load_reader(path)
    if reader is None:
        return [
            Paragraph(
                "<i>Preview gambar tidak dapat dimuat (file tidak ditemukan atau format tidak didukung).</i>",
                styles["center"],
            )
        ]
    try:
        # reportlab Image menerima path/file-like, bukan ImageReader mentah.
        img = Image(path)
        max_width = width
        max_height = 90 * mm
        scale = min(max_width / img.imageWidth, max_height / img.imageHeight)
        img.drawWidth = max(1.0, img.imageWidth * scale)
        img.drawHeight = max(1.0, img.imageHeight * scale)
        return [Spacer(1, 2 * mm), img, Spacer(1, 2 * mm)]
    except Exception:  # noqa: BLE001 — jangan pernah bikin PDF gagal
        return [Paragraph("<i>Preview gambar tidak dapat dimuat.</i>", styles["center"])]


def _assets_table(rows: Sequence[PlacementRow], styles: dict[str, ParagraphStyle]) -> Table:
    header = [Paragraph(f"<b>{col}</b>", styles["body"]) for col in ("Aset", "Kategori", "Z", "Ukuran px", "Harga", "Pos (x,y)")]
    data = [header]
    for row in rows:
        data.append(
            [
                Paragraph(row.asset_name or row.asset_id, styles["body"]),
                Paragraph(row.asset_category, styles["body"]),
                Paragraph(str(row.z_index), styles["body"]),
                Paragraph(f"{row.width_px:.0f}×{row.height_px:.0f}", styles["body"]),
                Paragraph(_fmt_rupiah(row.estimated_unit_price), styles["mono"]),
                Paragraph(f"{row.pos_x_px:.0f},{row.pos_y_px:.0f}", styles["mono"]),
            ]
        )
    if not rows:
        data.append([Paragraph("Belum ada aset terpasang.", styles["body"]), "", "", "", "", ""])

    table = Table(data, colWidths=[38 * mm, 24 * mm, 12 * mm, 24 * mm, 30 * mm, 30 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), "#1e293b"),
                ("TEXTCOLOR", (0, 0), (-1, 0), "#e2e8f0"),
                ("GRID", (0, 0), (-1, -1), 0.4, "#475569"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), ["#0f172a", "#111c2e"]),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _rab_table(lines: Sequence[RabLineItem], total: int, styles: dict[str, ParagraphStyle]) -> Table:
    data = [[Paragraph("<b>Item</b>", styles["body"]), Paragraph("<b>Subtotal</b>", styles["body"])]]
    for item in lines:
        data.append(
            [
                Paragraph(item.label, styles["body"]),
                Paragraph(_fmt_rupiah(item.subtotal), styles["mono"]),
            ]
        )
    data.append([Paragraph("<b>Total RAB</b>", styles["body"]), Paragraph(f"<b>{_fmt_rupiah(total)}</b>", styles["mono"])])

    table = Table(data, colWidths=[110 * mm, 50 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), "#1e293b"),
                ("TEXTCOLOR", (0, 0), (-1, 0), "#e2e8f0"),
                ("GRID", (0, 0), (-1, -1), 0.4, "#475569"),
                ("BACKGROUND", (0, -1), (-1, -1), "#1e3a5f"),
                ("SPAN", (0, -1), (0, -1)),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def build_project_pdf(data: ProjectPdfData) -> BytesIO:
    """Bangun PDF layout sheet dan kembalikan BytesIO (cursor di posisi awal)."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Booth Layout – {data.project.title}",
        author="Booth AI Studio",
    )
    styles = _build_styles()

    p = data.project
    story: list[Flowable] = []
    story.append(Paragraph(f"Booth Layout – {p.title}", styles["title"]))
    created_at = p.created_at.strftime("%Y-%m-%d %H:%M") if p.created_at else "tidak diketahui"
    story.append(
        Paragraph(
            f"Project ID: {p.id} · Dimulai: {created_at} UTC · "
            f"Export: {data.generated_at:%Y-%m-%d %H:%M} UTC",
            styles["body"],
        )
    )
    story.append(
        Paragraph(
            f"Dimensi: {p.booth_width_cm}×{p.booth_length_cm}×{p.booth_height_cm} cm · Tipe: {p.booth_type}",
            styles["body"],
        )
    )
    story.append(
        Paragraph(
            f"Preset lighting: <b>{p.lighting_preset}</b> · "
            f"intensity {p.light_intensity:.2f} · warmth {p.light_warmth:.2f} · "
            f"ambience {p.light_ambience:.2f}",
            styles["body"],
        )
    )

    # ---- preview visual ----
    story.append(Paragraph("Preview visual", styles["h2"]))
    story.extend(_preview_flowable(data.preview_image_path, 150, styles))

    # ---- aset terpasang ----
    story.append(Paragraph("Aset / elemen terpasang", styles["h2"]))
    story.append(_assets_table(data.placements, styles))

    # ---- RAB ----
    story.append(Paragraph("Estimasi biaya – Instant RAB Estimator", styles["h2"]))
    story.append(_rab_table(data.rab_lines, data.rab_total, styles))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(f"Total estimasi: <b>{_fmt_rupiah(data.rab_total)}</b>", styles["body"]))

    # ---- ringkasan kanvas ----
    story.append(PageBreak())
    story.append(Paragraph("Ringkasan kanvas", styles["h2"]))
    total_px_w = sum(r.width_px for r in data.placements)
    total_px_h = sum(r.height_px for r in data.placements)
    story.append(Paragraph(f"Total placement: {len(data.placements)}", styles["body"]))
    story.append(Paragraph(f"Total luas aset (px²): {total_px_w * total_px_h:,}", styles["body"]))
    story.append(Paragraph(f"Z-index tertinggi: {max((r.z_index for r in data.placements), default=0)}", styles["body"]))

    doc.build(story)
    buffer.seek(0)
    return buffer