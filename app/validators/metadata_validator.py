"""Adobe Stock Metadata Validator & Normalizer (Title, Keywords 30-45, Category 1-21)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import (
    ADOBE_STOCK_CATEGORIES,
    MAX_KEYWORDS,
    MAX_TITLE_LENGTH,
    MIN_KEYWORDS,
)
from app.validators.ip_guard import IPGuard

# High-value commercial fallback vector keywords (strictly generic, IP-free, English)
GENERIC_COMMERCIAL_VECTOR_POOL: list[str] = [
    "vector",
    "illustration",
    "graphic",
    "design",
    "modern",
    "minimalist",
    "clean",
    "flat",
    "commercial",
    "background",
    "template",
    "banner",
    "poster",
    "concept",
    "creative",
    "contemporary",
    "stylized",
    "geometric",
    "digital",
    "artwork",
    "layout",
    "presentation",
    "marketing",
    "branding",
    "decorative",
    "symbol",
    "icon",
    "element",
    "composition",
    "visual",
    "colorful",
    "vibrant",
    "editorial",
    "print",
    "web",
    "no people",
    "nobody",
    "isolated",
    "scalable",
    "editable",
    "abstract",
    "shape",
    "art",
    "minimal",
    "stylish",
]


@dataclass
class MetadataValidationResult:
    valid: bool
    title: str
    keywords: list[str]
    category_id: int
    category_name: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _clean_keyword(raw: str) -> str:
    kw = re.sub(r"[^a-zA-Z0-9\s\-]", " ", str(raw or "")).strip().lower()
    kw = re.sub(r"\s+", " ", kw)
    return kw


def _clean_title(raw: str) -> str:
    # Remove commas/quotes/newlines that hurt CSV readability or violate Adobe guidelines
    title = re.sub(r"[\r\n\t]+", " ", str(raw or "")).strip()
    title = title.replace('"', "").replace(";", " ")
    # Avoid comma-spam keyword stuffing in title
    title = re.sub(r"\s*,\s*", " ", title)
    title = re.sub(r"\s+", " ", title).strip(" .-|")
    if len(title) > MAX_TITLE_LENGTH:
        cut = title[:MAX_TITLE_LENGTH].rsplit(" ", 1)[0]
        title = cut if len(cut) >= 20 else title[:MAX_TITLE_LENGTH]
    return title


def normalize_and_validate_metadata(
    title: str,
    keywords: list[str] | str,
    category_id: int,
    ip_guard: IPGuard,
    core_keywords: list[str] | None = None,
    fallback_keywords: list[str] | None = None,
    strict: bool = False,
) -> MetadataValidationResult:
    """
    Validate and normalize Adobe Stock metadata:
    - Title: natural English, <= 190 chars, IP-clean, non-empty.
    - Keywords: 30-45 unique English keywords, top 10 core keywords prioritized first, IP-clean.
    - Category: valid integer 1..21.
    """
    errors: list[str] = []
    warnings: list[str] = []

    clean_t = _clean_title(title)
    if not clean_t or len(clean_t) < 10:
        errors.append("Title is too short (minimum 10 characters).")
    if len(clean_t) > MAX_TITLE_LENGTH:
        errors.append(f"Title exceeds {MAX_TITLE_LENGTH} characters.")

    t_clean, t_hits = ip_guard.is_clean(clean_t)
    if not t_clean:
        terms = ", ".join(h["term"] for h in t_hits)
        errors.append(f"Title contains blocked IP/trademark terms: {terms}")

    # Parse keywords list
    if isinstance(keywords, str):
        raw_list = [k.strip() for k in keywords.split(",") if k.strip()]
    else:
        raw_list = [str(k).strip() for k in (keywords or []) if str(k).strip()]

    # Build ordered deduplicated list: prioritize core_keywords in top 10 slots
    ordered: list[str] = []
    seen: set[str] = set()

    def _add_candidate(candidate: str) -> None:
        ck = _clean_keyword(candidate)
        if not ck or len(ck) < 2 or ck in seen:
            return
        if ip_guard.find_violations(ck):
            warnings.append(f"Removed IP-restricted keyword: {ck}")
            return
        seen.add(ck)
        ordered.append(ck)

    if core_keywords:
        for ck in core_keywords[:10]:
            _add_candidate(ck)

    for rk in raw_list:
        _add_candidate(rk)

    if not strict and len(ordered) < MIN_KEYWORDS:
        for fk in (fallback_keywords or []):
            if len(ordered) >= 36:
                break
            _add_candidate(fk)
        for gk in GENERIC_COMMERCIAL_VECTOR_POOL:
            if len(ordered) >= 36:
                break
            _add_candidate(gk)

    # Cap to MAX_KEYWORDS (45)
    if len(ordered) > MAX_KEYWORDS:
        ordered = ordered[:MAX_KEYWORDS]
        warnings.append(f"Trimmed keywords to maximum {MAX_KEYWORDS}.")

    if len(ordered) < MIN_KEYWORDS:
        errors.append(f"Keyword count ({len(ordered)}) is below minimum {MIN_KEYWORDS}.")
    if len(ordered) > MAX_KEYWORDS:
        errors.append(f"Keyword count ({len(ordered)}) exceeds maximum {MAX_KEYWORDS}.")

    # Validate Adobe category ID (1..21)
    try:
        cat_int = int(category_id)
    except (TypeError, ValueError):
        cat_int = 8
        warnings.append("Invalid category ID defaulted to 8 (Graphic Resources).")

    if cat_int not in ADOBE_STOCK_CATEGORIES:
        if strict:
            errors.append(f"Category ID {cat_int} is outside Adobe Stock range 1..21.")
            cat_name = "Invalid"
        else:
            cat_int = 8
            cat_name = ADOBE_STOCK_CATEGORIES[8]
            warnings.append("Out-of-range category defaulted to 8 (Graphic Resources).")
    else:
        cat_name = ADOBE_STOCK_CATEGORIES[cat_int]

    return MetadataValidationResult(
        valid=len(errors) == 0,
        title=clean_t,
        keywords=ordered,
        category_id=cat_int,
        category_name=cat_name,
        errors=errors,
        warnings=warnings,
    )
