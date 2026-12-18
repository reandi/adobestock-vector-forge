"""IP, trademark, artist name, currency, and prohibited content safety guard."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import IP_BLACKLIST_PATH


class IPGuard:
    """Checks prompts, titles, and keywords against data/ip_blacklist.json."""

    def __init__(self, blacklist_path: Path | str | None = None) -> None:
        self.blacklist_path = Path(blacklist_path) if blacklist_path else IP_BLACKLIST_PATH
        self._data: dict[str, Any] = {}
        self._compiled: list[tuple[str, str, re.Pattern[str]]] = []
        self.reload()

    def reload(self) -> None:
        if not self.blacklist_path.exists():
            self._data = {"version": "1.0", "categories": {}, "custom_terms": []}
        else:
            self._data = json.loads(self.blacklist_path.read_text(encoding="utf-8"))

        compiled: list[tuple[str, str, re.Pattern[str]]] = []
        for cat, terms in self._data.get("categories", {}).items():
            for term in terms:
                clean = str(term).strip().lower()
                if clean:
                    pattern = re.compile(r"(?<![a-z0-9])" + re.escape(clean) + r"(?![a-z0-9])", re.IGNORECASE)
                    compiled.append((cat, clean, pattern))
        for term in self._data.get("custom_terms", []):
            clean = str(term).strip().lower()
            if clean:
                pattern = re.compile(r"(?<![a-z0-9])" + re.escape(clean) + r"(?![a-z0-9])", re.IGNORECASE)
                compiled.append(("custom_terms", clean, pattern))
        self._compiled = compiled

    def get_raw_data(self) -> dict[str, Any]:
        return self._data

    def save_raw_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Validate structure
        categories = payload.get("categories", {})
        if not isinstance(categories, dict):
            raise ValueError("categories must be an object mapping category name to list of strings")
        normalized_cats: dict[str, list[str]] = {}
        for k, v in categories.items():
            if isinstance(v, list):
                normalized_cats[str(k)] = sorted({str(t).strip().lower() for t in v if str(t).strip()})
        custom_terms = payload.get("custom_terms", [])
        if not isinstance(custom_terms, list):
            raise ValueError("custom_terms must be a list of strings")
        normalized_custom = sorted({str(t).strip().lower() for t in custom_terms if str(t).strip()})

        new_data = {
            "version": str(payload.get("version", "1.0")),
            "description": str(payload.get("description", self._data.get("description", ""))),
            "categories": normalized_cats,
            "custom_terms": normalized_custom,
        }
        self.blacklist_path.write_text(json.dumps(new_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.reload()
        return self._data

    def find_violations(self, text: str) -> list[dict[str, str]]:
        """Return list of {category, term} violations found in text."""
        if not text:
            return []
        hits: list[dict[str, str]] = []
        seen: set[str] = set()
        for cat, term, pattern in self._compiled:
            if term not in seen and pattern.search(text):
                seen.add(term)
                hits.append({"category": cat, "term": term})
        return hits

    def is_clean(self, text: str) -> tuple[bool, list[dict[str, str]]]:
        hits = self.find_violations(text)
        return (len(hits) == 0), hits

    def filter_keywords(self, keywords: list[str]) -> tuple[list[str], list[str]]:
        """Strip any keyword containing blacklisted IP terms. Returns (clean_keywords, removed_keywords)."""
        clean: list[str] = []
        removed: list[str] = []
        for kw in keywords:
            if self.find_violations(kw):
                removed.append(kw)
            else:
                clean.append(kw)
        return clean, removed
