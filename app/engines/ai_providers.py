"""Modular $0 AI Providers: Google Gemini (google-genai) + OpenAI-Compatible Free Providers + RPM Rate Limiter."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Any

import httpx

from app.config import ADOBE_STOCK_CATEGORIES, get_settings
from app.engines.concept_matrix import ConceptSpec


class AsyncRPMRateLimiter:
    """Sliding-window Requests-Per-Minute rate limiter safe for Free Tier APIs."""

    def __init__(self, rpm: int = 10) -> None:
        self.rpm = max(1, rpm)
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    def set_rpm(self, rpm: int) -> None:
        self.rpm = max(1, rpm)

    async def acquire(self) -> float:
        """Wait until a request slot is available. Returns total seconds waited."""
        waited = 0.0
        while True:
            async with self._lock:
                now = time.monotonic()
                while self._timestamps and (now - self._timestamps[0]) >= 60.0:
                    self._timestamps.popleft()
                if len(self._timestamps) < self.rpm:
                    self._timestamps.append(now)
                    return waited
                sleep_for = 60.0 - (now - self._timestamps[0]) + 0.15
            await asyncio.sleep(max(0.1, sleep_for))
            waited += max(0.1, sleep_for)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse JSON object from LLM text output (stripping markdown fences if present)."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        obj = json.loads(text[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("AI provider did not return a valid JSON object.")


def build_svg_generation_prompt(concept: ConceptSpec) -> str:
    """Build strict Adobe-Stock-compliant single-call JSON prompt for Mode A (LLM-to-SVG)."""
    pal = concept.palette
    categories_ref = ", ".join(f"{k}={v}" for k, v in ADOBE_STOCK_CATEGORIES.items())
    return f"""You are a Senior Commercial Vector Illustrator creating original Adobe Stock vector artwork.
Return ONLY a single valid JSON object (no markdown fences, no commentary) with this exact schema:
{{
  "svg": "<svg xmlns=\\"http://www.w3.org/2000/svg\\" viewBox=\\"0 0 {concept.svg_width} {concept.svg_height}\\" width=\\"{concept.svg_width}\\" height=\\"{concept.svg_height}\\">...</svg>",
  "title": "Natural commercial English title, max 175 characters, no commas, no brand names",
  "keywords": ["35 to 42 unique lowercase English keywords, TOP 10 MOST IMPORTANT SUBJECT/CONCEPT KEYWORDS FIRST"],
  "category_id": {concept.adobe_category_id}
}}

CONCEPT BRIEF (6 DIMENSIONS):
- Theme: {concept.category_label} ({concept.theme_type})
- Main Subject: {concept.subject}
- Composition / Layout: {concept.composition_label} — {concept.composition_desc}
- Vector Style: {concept.style_label} — {concept.style_desc}
- Harmonious RGB Hex Palette: bg={pal['bg']}, primary={pal['primary']}, secondary={pal['secondary']}, accent={pal['accent']}, dark={pal['dark']}, light={pal['light']}
- Artboard: viewBox="0 0 {concept.svg_width} {concept.svg_height}"

STRICT ADOBE STOCK TECHNICAL & LEGAL RULES (VIOLATION = AUTOMATIC REJECTION):
1. ZERO text elements: NEVER use <text>, <tspan>, <textPath>, letters, numbers, or faux typography anywhere in the SVG.
2. ZERO raster/unsafe tags: NEVER use <image>, data:image/, <script>, <foreignObject>, <filter>, feGaussianBlur, or external http/https URLs (only standard xmlns="http://www.w3.org/2000/svg").
3. ZERO hidden/empty layers: NEVER use display="none", visibility="hidden", or opacity="0".
4. CLEAN RGB HEX COLORS ONLY: Use clean 6-digit #RRGGBB hex colors (no CMYK, no broken colors).
5. GEOMETRIC RICHNESS: Compose at least 18 to 45 clean, purposeful vector shapes (<path>, <polygon>, <circle>, <rect>, <ellipse>, <polyline>) organized in clean semantic <g> layers with crisp proportions and balanced commercial negative space.
6. IP & TRADEMARK SAFETY: 100% original artwork. Zero logos, brands, trademarks, copyrighted characters, artist names, or official currency designs.
7. METADATA SEO:
   - Title: natural English, commercial buyer-friendly, 60-160 chars, NO commas, NO keyword stuffing.
   - Keywords: 36-42 unique lowercase English keywords. Put the 10 most critical subject/concept keywords first. Include "no people" and "nobody".
   - Category ID must be an integer from Adobe Stock list: {categories_ref}.
"""


def build_blueprint_prompt(concept: ConceptSpec) -> str:
    """Build single-call JSON Blueprint prompt for Mode B (Hybrid AI Blueprint + Local Procedural Composer)."""
    pal = concept.palette
    return f"""You are a Commercial Vector Art Director designing a reusable parametric SVG Blueprint for Adobe Stock.
Return ONLY a single valid JSON object (no markdown fences) with this exact schema:
{{
  "archetype": "one of: landscape_layers, architectural_arch, isometric_blocks, botanical_emblem, radial_orb, geometric_waves, infographic_pillars, festive_lanterns",
  "focal_motif": "short descriptive phrase for the primary visual motif",
  "layer_density": 4,
  "shape_complexity": 24,
  "accent_motif": "one of: stars, dots, concentric_rings, diagonal_lines, leaves, hexagons, sparkles, arches",
  "stroke_mode": "solid_flat or monoline_accent",
  "palette_overrides": {{
    "bg": "{pal['bg']}",
    "primary": "{pal['primary']}",
    "secondary": "{pal['secondary']}",
    "accent": "{pal['accent']}",
    "dark": "{pal['dark']}",
    "light": "{pal['light']}"
  }},
  "title_template": "Natural English commercial vector title template describing {concept.subject} in {concept.style_label} style (no commas, <= 170 chars)",
  "keywords": ["36 to 42 unique lowercase English Adobe Stock keywords with TOP 10 core subject keywords first, include 'no people' and 'nobody'"],
  "category_id": {concept.adobe_category_id}
}}

Design for:
- Category/Season: {concept.category_label}
- Subject: {concept.subject}
- Style: {concept.style_label}
- Composition: {concept.composition_label}
Ensure 100% IP/trademark-free commercial terms and clean #RRGGBB hex colors.
"""


class AIProvider(ABC):
    """Abstract base interface so any free open-source or cloud LLM can be plugged in."""

    name: str = "base"

    def __init__(self, rate_limiter: AsyncRPMRateLimiter) -> None:
        self.rate_limiter = rate_limiter

    @abstractmethod
    async def generate_json(self, prompt: str, max_retries: int = 4) -> dict[str, Any]:
        """Generate a structured JSON dict with RPM throttling and 429 exponential backoff."""


class GeminiProvider(AIProvider):
    """Google AI Studio Free Tier provider using official google-genai SDK."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, rate_limiter: AsyncRPMRateLimiter) -> None:
        super().__init__(rate_limiter)
        self.api_key = api_key
        self.model = model

    async def generate_json(self, prompt: str, max_retries: int = 4) -> dict[str, Any]:
        if not self.api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Add your free Google AI Studio API key in Settings."
            )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        last_err: Exception | None = None
        active_model = self.model
        fallback_models = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash-lite"]

        for attempt in range(max_retries):
            await self.rate_limiter.acquire()
            try:
                def _call(model_name: str = active_model) -> str:
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.85,
                            response_mime_type="application/json",
                        ),
                    )
                    return resp.text or ""

                raw = await asyncio.to_thread(_call)
                return _extract_json_object(raw)
            except Exception as exc:
                last_err = exc
                msg = str(exc).lower()
                is_not_found = ("404" in msg) or ("not_found" in msg) or ("no longer available" in msg)
                if is_not_found:
                    next_candidates = [m for m in fallback_models if m != active_model]
                    if next_candidates:
                        active_model = next_candidates[0]
                        fallback_models = next_candidates[1:]
                        self.model = active_model
                        continue
                is_rate_limit = ("429" in msg) or ("resource_exhausted" in msg) or ("quota" in msg)
                is_transient = ("503" in msg) or ("500" in msg) or ("timeout" in msg) or ("unavailable" in msg)
                if (is_rate_limit or is_transient) and attempt < max_retries - 1:
                    backoff = (2 ** attempt) * (4.0 if is_rate_limit else 1.5) + random.uniform(0.2, 1.2)
                    await asyncio.sleep(backoff)
                    continue
                raise

        raise RuntimeError(f"Gemini request failed after {max_retries} retries: {last_err}")


class OpenAICompatibleProvider(AIProvider):
    """Modular adapter for free OpenAI-compatible APIs (Groq, OpenRouter Free, local Ollama)."""

    name = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        rate_limiter: AsyncRPMRateLimiter,
    ) -> None:
        super().__init__(rate_limiter)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    async def generate_json(self, prompt: str, max_retries: int = 4) -> dict[str, Any]:
        if not self.base_url or not self.model:
            raise RuntimeError("OpenAI-compatible base_url and model must be configured in Settings.")

        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "temperature": 0.85,
            "messages": [
                {"role": "system", "content": "Return ONLY valid raw JSON matching the user schema."},
                {"role": "user", "content": prompt},
            ],
        }

        last_err: Exception | None = None
        async with httpx.AsyncClient(timeout=90.0) as client:
            for attempt in range(max_retries):
                await self.rate_limiter.acquire()
                try:
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        if attempt < max_retries - 1:
                            backoff = (2 ** attempt) * 3.0 + random.uniform(0.2, 1.0)
                            await asyncio.sleep(backoff)
                            continue
                    resp.raise_for_status()
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    return _extract_json_object(content)
                except Exception as exc:
                    last_err = exc
                    if attempt < max_retries - 1:
                        await asyncio.sleep((2 ** attempt) * 2.0)
                        continue
                    raise

        raise RuntimeError(f"OpenAI-compatible provider failed: {last_err}")


_GLOBAL_RATE_LIMITER = AsyncRPMRateLimiter(rpm=10)


def get_active_provider() -> AIProvider | None:
    """Instantiate the configured AI provider if credentials are present, else return None."""
    s = get_settings()
    _GLOBAL_RATE_LIMITER.set_rpm(s["ai_rpm_limit"])

    if s["ai_provider"] == "openai_compatible":
        if s["openai_compat_base_url"] and s["openai_compat_model"]:
            return OpenAICompatibleProvider(
                base_url=s["openai_compat_base_url"],
                api_key=s["openai_compat_api_key"],
                model=s["openai_compat_model"],
                rate_limiter=_GLOBAL_RATE_LIMITER,
            )
        return None

    # Default: Gemini
    if s["gemini_api_key"]:
        return GeminiProvider(
            api_key=s["gemini_api_key"],
            model=s["gemini_model"],
            rate_limiter=_GLOBAL_RATE_LIMITER,
        )
    return None
