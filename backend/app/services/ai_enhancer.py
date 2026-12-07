"""Abstraksi AI Prompt Enhancer (Hermes Agent / LLM).

Aturan [00]: bila LLM_API_URL / LLM_API_KEY belum diisi, otomatis fallback ke MockPromptEnhancer
dengan mode: "mock" tanpa error dan tanpa menebak model lokal.

Enhancer menerima `DesignContext` (metadata proyek, referensi, aset/pemasangan, LoRA) sehingga
prompt hasilnya benar-benar berkontekstur — bukan sekadar menambahkan frasa preset.
Bila provider eksternal gagal, error asli dicatat dan dilaporkan lewat `fallback_reason`.
"""
from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import func, select

from app.core.config import settings
from app.db.models import CanvasPlacement, CuratedReference, Project, UserAsset
from app.services.booth_policy import append_booth_negative

logger = logging.getLogger("booth.ai_enhancer")

PRESET_PROMPTS = {
    "expo_bright": "clean studio exhibition lighting, 5500K daylight LED overhead, sharp reflections, high contrast architecture photography, 8k resolution, octane render",
    "warm_gallery": "warm ambient spotlights, 3200K tungsten museum lighting, cozy timber texture accents, soft golden shadows, interior design showcase",
    "tech_neon": "futuristic cybernetic neon blue and magenta ambient edge lighting, dark slate background, matte metallic surfaces, ray-traced reflections",
    "daylight_atrium": "natural sunlight streaming through glass ceiling, soft atmospheric volumetric rays, bright spacious exhibition hall, realistic shadow falloff",
    "expo_daylight": "clean expo daylight, 5000K neutral daylight, bright booth interior, soft reflections, crisp architectural photography",
    "warm_boutique": "warm boutique lighting, 2700K soft ambient, wood and fabric textures, golden cozy glow, intimate exhibition mood",
    "dramatic_spotlight": "dramatic spotlighting, high contrast, dark backdrop with focused beam, moody theatrical booth lighting",
    "neon_futuristic": "neon futuristic lighting, cyan and magenta LED accents, glowing edges, futuristic tech booth, cinematic night atmosphere",
}


@dataclass(frozen=True, slots=True)
class DesignContext:
    """Ringkasan konteks desain proyek yang dipakai memperkaya prompt."""

    project_id: str | None = None
    project_title: str | None = None
    booth_spec: str | None = None
    reference_caption: str | None = None
    reference_tags: tuple[str, ...] = ()
    reference_image_url: str | None = None
    asset_count: int = 0
    placement_count: int = 0
    lighting_preset: str | None = None
    light_intensity: float | None = None
    light_warmth: float | None = None
    light_ambience: float | None = None

    def brief(self) -> str:
        parts: list[str] = []
        if self.project_title:
            parts.append(f"judul proyek: {self.project_title}")
        if self.booth_spec:
            parts.append(f"spesifikasi booth: {self.booth_spec}")
        if self.reference_caption:
            tags = f" (tag: {', '.join(self.reference_tags)})" if self.reference_tags else ""
            parts.append(f"referensi kurasi: {self.reference_caption}{tags}")
        if self.lighting_preset:
            parts.append(
                f"preset pencahayaan aktif: {self.lighting_preset} "
                f"(intensity {self.light_intensity:.2f}, warmth {self.light_warmth:.2f}, "
                f"ambience {self.light_ambience:.2f})"
            )
        if self.asset_count or self.placement_count:
            parts.append(
                f"konteks kanvas: {self.placement_count} pemasangan dari {self.asset_count} aset"
            )
        return "; ".join(parts)


@dataclass(frozen=True, slots=True)
class EnhanceResult:
    prompt_enhanced: str
    negative_prompt: str
    mode: str                 # mock | live
    provider: str             # mock | llm
    fallback_reason: str | None = None
    context_brief: str = ""


def _loads_json_list(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return ()
    if isinstance(value, list):
        return tuple(str(item) for item in value if item)
    return ()


async def build_design_context(db, project_id: str) -> DesignContext | None:
    """Bangun konteks desain dari DB. Kembalikan None bila proyek tidak ada."""
    project = await db.get(Project, project_id)
    if project is None:
        return None

    reference = await db.get(CuratedReference, project.reference_id) if project.reference_id else None

    asset_count = await db.scalar(
        select(func.count(UserAsset.id)).where(UserAsset.user_id == project.user_id)
    )
    placement_count = await db.scalar(
        select(func.count(CanvasPlacement.id)).where(CanvasPlacement.project_id == project.id)
    )

    booth_spec = (
        f"{project.booth_width_cm}x{project.booth_length_cm}x{project.booth_height_cm} cm · "
        f"{project.booth_type} · {project.lighting_preset}"
    )

    return DesignContext(
        project_id=project.id,
        project_title=project.title,
        booth_spec=booth_spec,
        reference_caption=reference.caption_text if reference else None,
        reference_tags=_loads_json_list(reference.style_tags) if reference else (),
        reference_image_url=reference.image_url if reference else None,
        asset_count=int(asset_count or 0),
        placement_count=int(placement_count or 0),
        lighting_preset=project.lighting_preset,
        light_intensity=project.light_intensity,
        light_warmth=project.light_warmth,
        light_ambience=project.light_ambience,
    )


class PromptEnhancer(ABC):
    @abstractmethod
    async def enhance(
        self,
        prompt_raw: str,
        lighting_preset: str = "expo_bright",
        context: DesignContext | None = None,
        *,
        base_prompt: str | None = None,
        extra_prompt: str | None = None,
    ) -> EnhanceResult:
        """Kembalikan EnhanceResult (prompt, negative, mode, provider, fallback_reason).

        ``base_prompt`` adalah blok ground truth dari Spatial Prompt Compiler
        (reference DNA + spatial manifest + lighting + strict preservation).
        ``extra_prompt`` adalah arah refinement tambahan dari klien. Keduanya
        wajib tetap muncul di output final; LLM tidak boleh membuang konteks.
        """


def _normalize_space(text: str) -> str:
    return " ".join((text or "").split())


def merge_enhanced_prompt(
    llm_prompt: str,
    *,
    base_prompt: str | None,
    subject: str,
    extra_prompt: str | None,
) -> str:
    """Jaga agar base context dan teks klien tidak pernah terbuang oleh LLM.

    Bila LLM hanya meringkas, blok ground truth dan subjek klien disisipkan
    ulang apa adanya. Ini menjamin "user edits are NEVER discarded".
    """
    cleaned = (llm_prompt or "").strip()
    if not cleaned:
        raise ValueError("respons LLM kosong")

    missing: list[str] = []
    normalized_cleaned = _normalize_space(cleaned)

    if base_prompt and _normalize_space(base_prompt) and _normalize_space(base_prompt) not in normalized_cleaned:
        missing.append(base_prompt.strip())
    if subject and _normalize_space(subject) not in normalized_cleaned:
        missing.append(f"CLIENT SUBJECT (preserve verbatim):\n{subject.strip()}")
    if (
        extra_prompt
        and _normalize_space(extra_prompt)
        and _normalize_space(extra_prompt) != _normalize_space(subject)
        and _normalize_space(extra_prompt) not in normalized_cleaned
    ):
        missing.append(f"CLIENT REFINED DIRECTION (preserve verbatim):\n{extra_prompt.strip()}")

    if not missing:
        return cleaned
    separator = "" if cleaned.endswith("\n\n") else "\n\n"
    return cleaned + separator + "\n\n".join(missing)


class MockPromptEnhancer(PromptEnhancer):
    """Fallback deterministik: memperkaya prompt dengan brief desain tanpa jaringan."""

    provider_name = "mock"

    async def enhance(
        self,
        prompt_raw: str,
        lighting_preset: str | None = "expo_bright",
        context: DesignContext | None = None,
        *,
        base_prompt: str | None = None,
        extra_prompt: str | None = None,
    ) -> EnhanceResult:
        effective_preset = lighting_preset or (context.lighting_preset if context else None) or "expo_bright"
        preset_detail = PRESET_PROMPTS.get(effective_preset, PRESET_PROMPTS["expo_bright"])
        brief = context.brief() if context else ""
        brief_clause = f" design brief: {brief};" if brief else ""
        subject = (prompt_raw or "").strip()

        sections: list[str] = []
        if base_prompt and base_prompt.strip():
            sections.append(base_prompt.strip())

        enhanced = (
            f"Photorealistic 8K render of {subject}, "
            f"professional booth architecture, {preset_detail},{brief_clause} "
            "ultra-detailed textures, 35mm lens, architectural digest featured, flawless composition"
        )
        refined = (extra_prompt or "").strip()
        if refined and refined != subject:
            enhanced += (
                "\n\nClient refined direction (preserve verbatim): "
                f"{refined}"
            )
        sections.append(enhanced)

        negative = append_booth_negative(
            "blurry, low quality, distorted geometry, oversaturated, noisy, watermark, "
            "extra limbs, out of focus, bad proportions, draft, inconsistent booth scale"
        )
        logger.debug(
            "mock enhance | preset=%s | brief=%d chars | base=%s",
            lighting_preset,
            len(brief),
            bool(base_prompt),
        )
        return EnhanceResult(
            prompt_enhanced="\n\n".join(sections),
            negative_prompt=negative,
            mode="mock",
            provider=self.provider_name,
            context_brief=brief,
        )


class ExternalHTTPPromptEnhancer(PromptEnhancer):
    provider_name = "llm"

    def __init__(self, api_url: str, api_key: str, model: str = "gpt-4o") -> None:
        self.api_url = api_url.rstrip("/")
        if not self.api_url.endswith("/chat/completions"):
            if self.api_url.endswith("/v1"):
                self.api_url += "/chat/completions"
            else:
                self.api_url += "/v1/chat/completions"
        self.api_key = api_key
        self.model = model
        self._fallback = MockPromptEnhancer()

    def _system_message(self, brief: str, base_prompt: str | None) -> str:
        constraints = (
            f" Konteks desain yang wajib dipertahankan: {brief}." if brief else ""
        )
        base_rule = (
            " BASE CONTEXT di bawah adalah ground truth: pertahankan SETIAP aset, zona "
            "placement, dimensi fisik, cue spatial, lighting, dan aturan strict preservation "
            "secara eksplisit. Jangan meringkas, jangan menghapus item."
            if base_prompt
            else ""
        )
        return (
            "You are the Prompt Enhancer for Virtual Exhibition Booths. "
            "Tulis ulang prompt menjadi satu paragraf visual yang konkret (material, lighting, "
            "composition, detail arsitektur) tanpa mengubah maksud klien, dan pertahankan "
            f"spesifikasi booth dari konteks.{constraints}{base_rule} "
            "Subjek klien harus tetap muncul apa adanya. "
            "Respons JSON saja: {'prompt_enhanced': '...', 'negative_prompt': '...'}"
        )

    async def enhance(
        self,
        prompt_raw: str,
        lighting_preset: str = "expo_bright",
        context: DesignContext | None = None,
        *,
        base_prompt: str | None = None,
        extra_prompt: str | None = None,
    ) -> EnhanceResult:
        if not self.api_url or not self.api_key:
            return await self._fallback.enhance(
                prompt_raw,
                lighting_preset,
                context,
                base_prompt=base_prompt,
                extra_prompt=extra_prompt,
            )

        brief = context.brief() if context else ""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        context_parts: list[str] = []
        if base_prompt and base_prompt.strip():
            context_parts.append(
                "BASE CONTEXT (preserve every item and constraint):\n"
                f"{base_prompt.strip()}"
            )
        context_parts.append(f"CLIENT SUBJECT (preserve verbatim):\n{prompt_raw.strip()}")
        if (
            extra_prompt
            and extra_prompt.strip()
            and extra_prompt.strip() != prompt_raw.strip()
        ):
            context_parts.append(
                "CLIENT REFINED DIRECTION (preserve verbatim):\n"
                f"{extra_prompt.strip()}"
            )
        context_parts.append(f"Refine into one visual paragraph. Lighting: {lighting_preset}.")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self._system_message(brief, base_prompt)},
                {"role": "user", "content": "\n\n".join(context_parts)},
            ],
            "temperature": 0.4,
            "max_tokens": 900,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                res = await client.post(self.api_url, json=payload, headers=headers)
                if res.status_code != 200:
                    logger.warning(
                        "LLM enhancement HTTP %s | url=%s | body=%s",
                        res.status_code,
                        httpx.URL(self.api_url).host,
                        res.text[:300],
                    )
                    return await self._fallback.enhance(
                        prompt_raw,
                        lighting_preset,
                        context,
                        base_prompt=base_prompt,
                        extra_prompt=extra_prompt,
                    )

                content = res.json()["choices"][0]["message"]["content"]
                parsed = self._parse_json_content(content)
                enhanced = str(parsed.get("prompt_enhanced") or "").strip()
                if not enhanced:
                    raise ValueError("respons LLM tidak memuat prompt_enhanced")
                negative = append_booth_negative(
                    str(parsed.get("negative_prompt") or "blurry, low quality, distorted")
                )
                # Wajib: base context + teks klien tidak pernah hilang walau LLM meringkas.
                enhanced = merge_enhanced_prompt(
                    enhanced,
                    base_prompt=base_prompt,
                    subject=prompt_raw,
                    extra_prompt=extra_prompt,
                )
                logger.info(
                    "LLM enhancement berhasil | model=%s | brief=%d chars | base=%s",
                    self.model,
                    len(brief),
                    bool(base_prompt),
                )
                return EnhanceResult(
                    prompt_enhanced=enhanced,
                    negative_prompt=negative,
                    mode="live",
                    provider=self.provider_name,
                    context_brief=brief,
                )
        except Exception as exc:  # noqa: BLE001 - fallback wajib, tapi selalu tercatat
            logger.warning(
                "LLM enhancement gagal: %s: %s | url=%s",
                exc.__class__.__name__,
                str(exc)[:300],
                httpx.URL(self.api_url).host if self.api_url else "unknown",
            )
            result = await self._fallback.enhance(
                prompt_raw,
                lighting_preset,
                context,
                base_prompt=base_prompt,
                extra_prompt=extra_prompt,
            )
            return EnhanceResult(
                prompt_enhanced=result.prompt_enhanced,
                negative_prompt=result.negative_prompt,
                mode="mock",
                provider="mock",
                fallback_reason=f"llm: {exc.__class__.__name__}: {exc}",
                context_brief=brief,
            )

    @staticmethod
    def _parse_json_content(content: str) -> dict[str, Any]:
        text = (content or "").strip()
        if text.startswith("```json"):
            text = text[7:]
        if text.endswith("```"):
            text = text[:-3]
        parsed = json.loads(text.strip())
        if not isinstance(parsed, dict):
            raise ValueError("respons LLM bukan JSON object")
        return parsed


def get_prompt_enhancer() -> PromptEnhancer:
    url = getattr(settings, "llm_api_url", None)
    key = getattr(settings, "llm_api_key", None)
    model = getattr(settings, "llm_model_name", "gpt-4o")
    if url and key:
        return ExternalHTTPPromptEnhancer(url, key, model=model)
    return MockPromptEnhancer()