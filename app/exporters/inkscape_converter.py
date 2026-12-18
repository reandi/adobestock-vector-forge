"""Inkscape CLI converter for Adobe Stock EPS (PS Level 2 / EPS 10 compatible) and high-res sRGB JPG (>= 10 MP)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageCms

from app.config import ASPECT_RATIO_SPECS, MAX_ADOBE_FILE_BYTES, MIN_JPG_MEGAPIXELS


@dataclass
class ConversionResult:
    eps_path: Path
    jpg_path: Path
    eps_size_bytes: int
    jpg_size_bytes: int
    jpg_width: int
    jpg_height: int
    megapixels: float


def check_inkscape_available() -> tuple[bool, str]:
    """Return (available, version_or_error)."""
    bin_path = shutil.which("inkscape")
    if not bin_path:
        return False, "Inkscape CLI not found in PATH"
    try:
        res = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            return True, (res.stdout.strip() or res.stderr.strip())
        return False, res.stderr.strip() or "Inkscape returned non-zero exit status"
    except Exception as exc:
        return False, str(exc)


def _get_srgb_icc_bytes() -> bytes | None:
    try:
        profile = ImageCms.createProfile("sRGB")
        return ImageCms.ImageCmsProfile(profile).tobytes()
    except Exception:
        return None


def convert_svg_to_eps_and_jpg(
    svg_path: Path,
    out_eps_path: Path,
    out_jpg_path: Path,
    aspect_ratio: str = "3:2",
) -> ConversionResult:
    """
    Convert a sanitized SVG into:
    1) EPS (PostScript Level 2 / EPS 10 compatible) via Inkscape CLI.
    2) High-resolution sRGB JPG (>= 10 MP, e.g. 4500x3000 for 3:2) via Inkscape CLI + Pillow.
    Validates integrity of every exported artifact.
    """
    inkscape_bin = shutil.which("inkscape")
    if not inkscape_bin:
        raise RuntimeError("Inkscape CLI is required for EPS+JPG conversion. Run ./install.sh to install Inkscape.")

    if not svg_path.exists():
        raise FileNotFoundError(f"Source SVG does not exist: {svg_path}")

    spec = ASPECT_RATIO_SPECS.get(aspect_ratio, ASPECT_RATIO_SPECS["3:2"])
    target_w = spec["jpg_width"]
    target_h = spec["jpg_height"]

    out_eps_path.parent.mkdir(parents=True, exist_ok=True)
    out_jpg_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Convert SVG -> EPS (PostScript Level 2)
    eps_cmd = [
        inkscape_bin,
        str(svg_path),
        "--export-type=eps",
        "--export-ps-level=2",
        "--export-ignore-filters",
        f"--export-filename={out_eps_path}",
    ]
    eps_res = subprocess.run(eps_cmd, capture_output=True, text=True, timeout=120)
    if eps_res.returncode != 0 or not out_eps_path.exists():
        raise RuntimeError(f"Inkscape EPS export failed: {eps_res.stderr.strip()}")

    eps_size = out_eps_path.stat().st_size
    if eps_size <= 0 or eps_size >= MAX_ADOBE_FILE_BYTES:
        raise RuntimeError(f"EPS file size ({eps_size} bytes) failed Adobe Stock integrity check.")

    with out_eps_path.open("rb") as f:
        header = f.read(64)
    if b"%!PS-Adobe" not in header:
        raise RuntimeError("Generated EPS file is missing valid PostScript EPS header.")

    # 2. Export high-res PNG via Inkscape, then save clean RGB sRGB JPG via Pillow
    with tempfile.TemporaryDirectory(prefix="asvf_jpg_") as tmpdir:
        tmp_png = Path(tmpdir) / "render.png"
        png_cmd = [
            inkscape_bin,
            str(svg_path),
            "--export-type=png",
            f"--export-width={target_w}",
            f"--export-height={target_h}",
            "--export-background=#ffffff",
            "--export-background-opacity=1.0",
            f"--export-filename={tmp_png}",
        ]
        png_res = subprocess.run(png_cmd, capture_output=True, text=True, timeout=120)
        if png_res.returncode != 0 or not tmp_png.exists():
            raise RuntimeError(f"Inkscape PNG render for JPG failed: {png_res.stderr.strip()}")

        icc_bytes = _get_srgb_icc_bytes()
        with Image.open(tmp_png) as img:
            rgb_img = img.convert("RGB")
            save_kwargs = {
                "format": "JPEG",
                "quality": 95,
                "subsampling": 0,
                "optimize": True,
            }
            if icc_bytes:
                save_kwargs["icc_profile"] = icc_bytes
            rgb_img.save(out_jpg_path, **save_kwargs)

    # 3. Validate exported JPG integrity
    if not out_jpg_path.exists():
        raise RuntimeError("Exported JPG file not found.")
    jpg_size = out_jpg_path.stat().st_size
    if jpg_size <= 0 or jpg_size >= MAX_ADOBE_FILE_BYTES:
        raise RuntimeError(f"JPG file size ({jpg_size} bytes) failed Adobe Stock integrity check.")

    with Image.open(out_jpg_path) as check_img:
        if check_img.mode != "RGB":
            raise RuntimeError(f"JPG color mode must be RGB, got {check_img.mode}.")
        jw, jh = check_img.size
        pixels = jw * jh
        if pixels < MIN_JPG_MEGAPIXELS:
            raise RuntimeError(
                f"JPG resolution {jw}x{jh} ({pixels/1e6:.2f} MP) is below Adobe Stock 10 MP target."
            )

    return ConversionResult(
        eps_path=out_eps_path,
        jpg_path=out_jpg_path,
        eps_size_bytes=eps_size,
        jpg_size_bytes=jpg_size,
        jpg_width=jw,
        jpg_height=jh,
        megapixels=round(pixels / 1_000_000.0, 2),
    )
