"""Central configuration, constants, and .env persistence for AdobeStock Vector Forge."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, set_key

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
STAGING_DIR = OUTPUT_DIR / "staging"
EXPORTS_DIR = OUTPUT_DIR / "exports"
STATIC_DIR = BASE_DIR / "static"
ENV_FILE = BASE_DIR / ".env"
DB_PATH = DATA_DIR / "history.db"
CALENDAR_PATH = DATA_DIR / "content_calendar.json"
IP_BLACKLIST_PATH = DATA_DIR / "ip_blacklist.json"

# Ensure directories exist
for _dir in (DATA_DIR, OUTPUT_DIR, STAGING_DIR, EXPORTS_DIR, STATIC_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

# Official Adobe Stock CSV Category IDs (1 to 21)
ADOBE_STOCK_CATEGORIES: dict[int, str] = {
    1: "Animals",
    2: "Buildings and Architecture",
    3: "Business",
    4: "Drinks",
    5: "The Environment",
    6: "States of Mind",
    7: "Food",
    8: "Graphic Resources",
    9: "Hobbies and Leisure",
    10: "Industry",
    11: "Landscapes",
    12: "Lifestyle",
    13: "People",
    14: "Plants and Flowers",
    15: "Culture and Religion",
    16: "Science",
    17: "Social Issues",
    18: "Sports",
    19: "Technology",
    20: "Transport",
    21: "Travel",
}

ASPECT_RATIO_SPECS: dict[str, dict[str, int]] = {
    "3:2": {
        "svg_width": 3000,
        "svg_height": 2000,
        "jpg_width": 4500,
        "jpg_height": 3000,
    },
    "16:9": {
        "svg_width": 3840,
        "svg_height": 2160,
        "jpg_width": 4800,
        "jpg_height": 2700,
    },
    "1:1": {
        "svg_width": 2500,
        "svg_height": 2500,
        "jpg_width": 3600,
        "jpg_height": 3600,
    },
}

MAX_ADOBE_FILE_BYTES = 45 * 1024 * 1024  # 45 MB limit
MIN_JPG_MEGAPIXELS = 10_000_000          # 10 MP minimum for high-res preview
MAX_TITLE_LENGTH = 190                   # Adobe max 200; safe cap 190
MIN_KEYWORDS = 30
MAX_KEYWORDS = 45
MIN_MEANINGFUL_SHAPES = 8


def _read_env_map() -> dict[str, str]:
    merged: dict[str, str] = {}
    if ENV_FILE.exists():
        raw = dotenv_values(ENV_FILE)
        for k, v in raw.items():
            if v is not None:
                merged[k] = v
    # Environment variables override file values when explicitly set and non-empty
    for key in (
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "AI_PROVIDER",
        "AI_RPM_LIMIT",
        "OPENAI_COMPAT_BASE_URL",
        "OPENAI_COMPAT_API_KEY",
        "OPENAI_COMPAT_MODEL",
        "PHASH_THRESHOLD",
        "SEASONAL_LEAD_MIN_DAYS",
        "SEASONAL_LEAD_MAX_DAYS",
        "APP_HOST",
        "APP_PORT",
    ):
        env_val = os.environ.get(key)
        if env_val is not None and env_val != "":
            merged[key] = env_val
    return merged


def get_settings() -> dict[str, Any]:
    env = _read_env_map()
    return {
        "gemini_api_key": env.get("GEMINI_API_KEY", "").strip(),
        "gemini_model": env.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash",
        "ai_provider": env.get("AI_PROVIDER", "gemini").strip() or "gemini",
        "ai_rpm_limit": max(1, min(60, int(env.get("AI_RPM_LIMIT", "10") or 10))),
        "openai_compat_base_url": env.get("OPENAI_COMPAT_BASE_URL", "").strip(),
        "openai_compat_api_key": env.get("OPENAI_COMPAT_API_KEY", "").strip(),
        "openai_compat_model": env.get("OPENAI_COMPAT_MODEL", "").strip(),
        "phash_threshold": max(0, min(32, int(env.get("PHASH_THRESHOLD", "10") or 10))),
        "seasonal_lead_min_days": max(1, int(env.get("SEASONAL_LEAD_MIN_DAYS", "60") or 60)),
        "seasonal_lead_max_days": max(7, int(env.get("SEASONAL_LEAD_MAX_DAYS", "90") or 90)),
        "app_host": env.get("APP_HOST", "127.0.0.1").strip() or "127.0.0.1",
        "app_port": int(env.get("APP_PORT", "8080") or 8080),
    }


def get_public_settings() -> dict[str, Any]:
    """Return settings safe for frontend display (masks secret keys)."""
    s = get_settings()
    gkey = s["gemini_api_key"]
    okey = s["openai_compat_api_key"]
    return {
        "gemini_api_key_set": bool(gkey),
        "gemini_api_key_masked": (gkey[:4] + "..." + gkey[-4:]) if len(gkey) > 8 else ("****" if gkey else ""),
        "gemini_model": s["gemini_model"],
        "ai_provider": s["ai_provider"],
        "ai_rpm_limit": s["ai_rpm_limit"],
        "openai_compat_base_url": s["openai_compat_base_url"],
        "openai_compat_api_key_set": bool(okey),
        "openai_compat_model": s["openai_compat_model"],
        "phash_threshold": s["phash_threshold"],
        "seasonal_lead_min_days": s["seasonal_lead_min_days"],
        "seasonal_lead_max_days": s["seasonal_lead_max_days"],
        "app_host": s["app_host"],
        "app_port": s["app_port"],
    }


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist settings updates to the local .env file and process env."""
    if not ENV_FILE.exists():
        ENV_FILE.write_text("# AdobeStock Vector Forge Local Environment\n", encoding="utf-8")

    key_map = {
        "gemini_api_key": "GEMINI_API_KEY",
        "gemini_model": "GEMINI_MODEL",
        "ai_provider": "AI_PROVIDER",
        "ai_rpm_limit": "AI_RPM_LIMIT",
        "openai_compat_base_url": "OPENAI_COMPAT_BASE_URL",
        "openai_compat_api_key": "OPENAI_COMPAT_API_KEY",
        "openai_compat_model": "OPENAI_COMPAT_MODEL",
        "phash_threshold": "PHASH_THRESHOLD",
        "seasonal_lead_min_days": "SEASONAL_LEAD_MIN_DAYS",
        "seasonal_lead_max_days": "SEASONAL_LEAD_MAX_DAYS",
    }
    for field, env_key in key_map.items():
        if field in updates and updates[field] is not None:
            val_str = str(updates[field]).strip()
            # Avoid overwriting existing API key if user submitted masked placeholder
            if field in ("gemini_api_key", "openai_compat_api_key") and ("..." in val_str or val_str == "****"):
                continue
            set_key(str(ENV_FILE), env_key, val_str, quote_mode="never")
            os.environ[env_key] = val_str
    return get_public_settings()
