"""Layer 3 Visual Perceptual Hash (pHash + dHash) Deduplication Engine."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import imagehash
from PIL import Image


@dataclass
class VisualHashResult:
    phash: str
    dhash: str
    is_duplicate: bool
    min_phash_distance: int
    min_dhash_distance: int
    min_distance: int
    matched_source: str = ""
    matched_ref_id: str = ""


def render_svg_to_png(svg_path: Path, png_path: Path, width: int = 512) -> Path:
    """Render an SVG file to PNG using fast rsvg-convert with Inkscape CLI fallback."""
    png_path.parent.mkdir(parents=True, exist_ok=True)
    rsvg_bin = shutil.which("rsvg-convert")
    if rsvg_bin:
        cmd = [
            rsvg_bin,
            "-w",
            str(width),
            "-b",
            "#ffffff",
            "-o",
            str(png_path),
            str(svg_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode == 0 and png_path.exists() and png_path.stat().st_size > 0:
            return png_path

    inkscape_bin = shutil.which("inkscape")
    if not inkscape_bin:
        raise RuntimeError(
            "Neither 'rsvg-convert' nor 'inkscape' was found in PATH. Run ./install.sh to install dependencies."
        )

    cmd = [
        inkscape_bin,
        str(svg_path),
        "--export-type=png",
        f"--export-width={width}",
        "--export-background=#ffffff",
        "--export-background-opacity=1.0",
        f"--export-filename={png_path}",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0 or not png_path.exists() or png_path.stat().st_size == 0:
        raise RuntimeError(f"Failed to render SVG to PNG via Inkscape: {res.stderr.strip()}")
    return png_path


def compute_image_hashes(png_path: Path) -> tuple[str, str]:
    """Compute perceptual hash (pHash) and difference hash (dHash) using Pillow + imagehash."""
    with Image.open(png_path) as img:
        rgb = img.convert("RGB")
        p = str(imagehash.phash(rgb))
        d = str(imagehash.dhash(rgb))
    return p, d


def compute_svg_visual_hashes(svg_content: str, render_width: int = 512) -> tuple[str, str]:
    """Convenience helper to hash raw SVG XML string via a temporary PNG."""
    with tempfile.TemporaryDirectory(prefix="asvf_hash_") as tmpdir:
        tmp = Path(tmpdir)
        svg_file = tmp / "input.svg"
        png_file = tmp / "preview.png"
        svg_file.write_text(svg_content, encoding="utf-8")
        render_svg_to_png(svg_file, png_file, width=render_width)
        return compute_image_hashes(png_file)


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Return Hamming distance between two hex-encoded imagehashes."""
    return int(imagehash.hex_to_hash(hash_a) - imagehash.hex_to_hash(hash_b))


def check_visual_uniqueness(
    phash: str,
    dhash: str,
    existing_records: list[dict[str, Any]],
    threshold: int = 10,
) -> VisualHashResult:
    """Compare candidate pHash & dHash against all stored records (assets + permanent_blacklist)."""
    min_p = 64
    min_d = 64
    matched_source = ""
    matched_ref = ""
    is_dup = False

    cand_p = imagehash.hex_to_hash(phash)
    cand_d = imagehash.hex_to_hash(dhash)

    for rec in existing_records:
        rp = rec.get("phash") or ""
        rd = rec.get("dhash") or ""
        if not rp or not rd:
            continue
        try:
            dp = int(cand_p - imagehash.hex_to_hash(rp))
            dd = int(cand_d - imagehash.hex_to_hash(rd))
        except Exception:
            continue

        if dp < min_p:
            min_p = dp
        if dd < min_d:
            min_d = dd

        best_pair = min(dp, dd)
        if best_pair <= threshold:
            is_dup = True
            matched_source = str(rec.get("source", "unknown"))
            matched_ref = str(rec.get("ref_id", ""))
            # Keep scanning to find true minimum distance, or record closest match
            if best_pair <= min(min_p, min_d):
                matched_source = str(rec.get("source", "unknown"))
                matched_ref = str(rec.get("ref_id", ""))

    return VisualHashResult(
        phash=phash,
        dhash=dhash,
        is_duplicate=is_dup,
        min_phash_distance=min_p,
        min_dhash_distance=min_d,
        min_distance=min(min_p, min_d),
        matched_source=matched_source,
        matched_ref_id=matched_ref,
    )
