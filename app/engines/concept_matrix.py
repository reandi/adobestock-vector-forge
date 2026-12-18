"""Layer 1: 6-Dimension Combinatorial Concept Matrix & SHA-256 Uniqueness Key Generator."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Any

from app.config import ASPECT_RATIO_SPECS
from app.database import LedgerDB
from app.engines.calendar_engine import CalendarEngine
from app.validators.ip_guard import IPGuard


@dataclass
class ConceptSpec:
    theme_type: str                 # "evergreen" or "seasonal"
    category_key: str               # theme id or event id
    category_label: str             # human-readable name
    season_event: str               # event name if seasonal, else ""
    subject: str
    composition_id: str
    composition_label: str
    composition_desc: str
    style_id: str
    style_label: str
    style_desc: str
    palette: dict[str, str]
    aspect_ratio: str
    svg_width: int
    svg_height: int
    adobe_category_id: int
    core_keywords: list[str]
    secondary_keywords: list[str]
    concept_key: str
    concept_hash: str
    variation_seed: int

    def to_prompt_dict(self) -> dict[str, Any]:
        return {
            "theme_type": self.theme_type,
            "category_key": self.category_key,
            "category_label": self.category_label,
            "season_event": self.season_event,
            "subject": self.subject,
            "composition": f"{self.composition_label} ({self.composition_desc})",
            "style": f"{self.style_label} ({self.style_desc})",
            "palette": self.palette,
            "aspect_ratio": self.aspect_ratio,
            "svg_width": self.svg_width,
            "svg_height": self.svg_height,
            "adobe_category_id": self.adobe_category_id,
            "core_keywords": self.core_keywords,
            "secondary_keywords": self.secondary_keywords,
            "concept_hash": self.concept_hash,
        }


def compute_concept_hash(
    category_key: str,
    subject: str,
    composition_id: str,
    style_id: str,
    palette_id: str,
    aspect_ratio: str,
    structural_variant: int = 0,
) -> tuple[str, str]:
    """Compute canonical concept key and SHA-256 hash across all 6 dimensions."""
    base = "|".join(
        [
            category_key.strip().lower(),
            subject.strip().lower(),
            composition_id.strip().lower(),
            style_id.strip().lower(),
            palette_id.strip().lower(),
            aspect_ratio.strip().lower(),
        ]
    )
    if structural_variant > 0:
        base = f"{base}|v{structural_variant}"
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()
    return base, digest


class ConceptMatrix:
    """Samples guaranteed-unused, IP-clean 6D concepts backed by LedgerDB."""

    def __init__(self, calendar_engine: CalendarEngine, db: LedgerDB, ip_guard: IPGuard) -> None:
        self.calendar = calendar_engine
        self.db = db
        self.ip_guard = ip_guard

    def sample_unique_concept(
        self,
        slot: dict[str, Any],
        allowed_styles: list[str] | None = None,
        allowed_ratios: list[str] | None = None,
        session_used_hashes: set[str] | None = None,
        max_attempts: int = 120,
    ) -> ConceptSpec:
        dims = self.calendar.get_matrix_dimensions()
        compositions = dims.get("compositions", [])
        all_styles = dims.get("vector_styles", [])
        palettes = dims.get("color_palettes", [])
        all_ratios = dims.get("aspect_ratios", [])

        styles = (
            [s for s in all_styles if s["id"] in allowed_styles]
            if allowed_styles
            else all_styles
        ) or all_styles
        ratios = (
            [r for r in all_ratios if r["id"] in allowed_ratios]
            if allowed_ratios
            else all_ratios
        ) or all_ratios

        theme_type = slot["theme_type"]
        if theme_type == "seasonal":
            ev = slot["event"]
            category_key = ev["id"]
            category_label = ev["name"]
            season_event = ev["name"]
            subjects = ev.get("commercial_angles", [])
            adobe_cat_id = int(ev.get("adobe_category_id", 8))
            core_kw = list(ev.get("core_keywords", []))
            sec_kw = list(ev.get("secondary_keywords", []))
        else:
            th = slot["theme"]
            category_key = th["id"]
            category_label = th["name"]
            season_event = ""
            subjects = th.get("subjects", [])
            adobe_cat_id = int(th.get("adobe_category_id", 8))
            core_kw = list(th.get("core_keywords", []))
            sec_kw = list(th.get("secondary_keywords", []))

        used_session = session_used_hashes if session_used_hashes is not None else set()

        for attempt in range(max_attempts):
            subject = random.choice(subjects)
            comp = random.choice(compositions)
            style = random.choice(styles)
            palette = random.choice(palettes)
            ratio_obj = random.choice(ratios)
            aspect_ratio = ratio_obj["id"]

            # Allow extra structural variation index only after exhausting base space
            variant_idx = 0 if attempt < 80 else (attempt - 79)

            # Check IP safety BEFORE committing concept
            ip_ok, _ = self.ip_guard.is_clean(f"{category_label} {subject} {style['label']}")
            if not ip_ok:
                continue

            concept_key, concept_hash = compute_concept_hash(
                category_key=category_key,
                subject=subject,
                composition_id=comp["id"],
                style_id=style["id"],
                palette_id=palette["id"],
                aspect_ratio=aspect_ratio,
                structural_variant=variant_idx,
            )

            if concept_hash in used_session:
                continue
            already_used, _ = self.db.is_concept_hash_used(concept_hash)
            if already_used:
                continue

            spec = ASPECT_RATIO_SPECS[aspect_ratio]
            seed = int(concept_hash[:8], 16)
            return ConceptSpec(
                theme_type=theme_type,
                category_key=category_key,
                category_label=category_label,
                season_event=season_event,
                subject=subject,
                composition_id=comp["id"],
                composition_label=comp["label"],
                composition_desc=comp["description"],
                style_id=style["id"],
                style_label=style["label"],
                style_desc=style["description"],
                palette=palette,
                aspect_ratio=aspect_ratio,
                svg_width=spec["svg_width"],
                svg_height=spec["svg_height"],
                adobe_category_id=adobe_cat_id,
                core_keywords=core_kw,
                secondary_keywords=sec_kw,
                concept_key=concept_key,
                concept_hash=concept_hash,
                variation_seed=seed,
            )

        raise RuntimeError(
            f"Unable to sample an unused IP-clean concept for '{category_key}' after {max_attempts} attempts."
        )
