"""Abstraksi AI Prompt Enhancer (Hermes Agent / LLM).

Aturan [00]: bila LLM_API_URL / LLM_API_KEY belum diisi, otomatis fallback ke MockPromptEnhancer
dengan mode: "mock" tanpa error dan tanpa menebak model lokal.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import time
from typing import Tuple

import httpx

from app.core.config import settings

PRESET_PROMPTS = {
    "expo_bright": "clean studio exhibition lighting, 5500K daylight LED overhead, sharp reflections, high contrast architecture photography, 8k resolution, octane render",
    "warm_gallery": "warm ambient spotlights, 3200K tungsten museum lighting, cozy timber texture accents, soft golden shadows, interior design showcase",
    "tech_neon": "futuristic cybernetic neon blue and magenta ambient edge lighting, dark slate background, matte metallic surfaces, ray-traced reflections",
    "daylight_atrium": "natural sunlight streaming through glass ceiling, soft atmospheric volumetric rays, bright spacious exhibition hall, realistic shadow falloff",
}


class PromptEnhancer(ABC):
    @abstractmethod
    async def enhance(
        self, prompt_raw: str, lighting_preset: str = "expo_bright"
    ) -> Tuple[str, str, str]:
        """Kembalikan (prompt_enhanced, negative_prompt, mode)."""


class MockPromptEnhancer(PromptEnhancer):
    async def enhance(
        self, prompt_raw: str, lighting_preset: str = "expo_bright"
    ) -> Tuple[str, str, str]:
        preset_detail = PRESET_PROMPTS.get(lighting_preset, PRESET_PROMPTS["expo_bright"])
        enhanced = (
            f"Photorealistic 8K render of {prompt_raw.strip()}, "
            f"professional booth architecture, {preset_detail}, "
            "ultra-detailed textures, 35mm lens, architectural digest featured, flawless composition"
        )
        negative = (
            "blurry, low quality, distorted geometry, oversaturated, noisy, watermark, "
            "extra limbs, out of focus, bad proportions, draft"
        )
        return enhanced, negative, "mock"


class ExternalHTTPPromptEnhancer(PromptEnhancer):
    def __init__(self, api_url: str, api_key: str, model: str = "gpt-4o"):
        self.api_url = api_url.rstrip("/")
        if not self.api_url.endswith("/chat/completions"):
            if self.api_url.endswith("/v1"):
                self.api_url += "/chat/completions"
            else:
                self.api_url += "/v1/chat/completions"
        self.api_key = api_key
        self.model = model
        self._fallback = MockPromptEnhancer()

    async def enhance(
        self, prompt_raw: str, lighting_preset: str = "expo_bright"
    ) -> Tuple[str, str, str]:
        if not self.api_url or not self.api_key:
            return await self._fallback.enhance(prompt_raw, lighting_preset)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        system_msg = "You are Hermes Prompt Enhancer for Virtual Exhibition Booths. Provide ONLY the enhanced prompt and negative prompt in JSON format: {'prompt_enhanced': '...', 'negative_prompt': '...'}"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": f"Enhance this booth prompt: {prompt_raw} with lighting: {lighting_preset}"}
            ],
            "temperature": 0.4,
            "max_tokens": 450
        }
        
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                res = await client.post(self.api_url, json=payload, headers=headers)
                if res.status_code == 200:
                    data = res.json()
                    content = data["choices"][0]["message"]["content"]
                    # Simple cleaning/parsing logic
                    import json
                    # Try to strip markdown if present
                    if content.startswith("```json"):
                        content = content[7:]
                    if content.endswith("```"):
                        content = content[:-3]
                    
                    parsed = json.loads(content.strip())
                    enhanced = parsed.get("prompt_enhanced", prompt_raw)
                    negative = parsed.get("negative_prompt", "blurry, low quality, distorted")
                    return enhanced, negative, "live"
        except Exception as e:
            # Log error if needed, but return fallback to avoid crash
            print(f"Enhancement error: {e}")
            pass

        return await self._fallback.enhance(prompt_raw, lighting_preset)


def get_prompt_enhancer() -> PromptEnhancer:
    url = getattr(settings, "llm_api_url", None)
    key = getattr(settings, "llm_api_key", None)
    model = getattr(settings, "llm_model_name", "gpt-4o")
    if url and key:
        return ExternalHTTPPromptEnhancer(url, key, model=model)
    return MockPromptEnhancer()
