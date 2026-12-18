"""Strict Adobe Stock SVG Sanitizer, Compliance Validator, and Anchor-Point Optimizer (lxml + scour/svgo)."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree
from scour import scour

from app.config import MAX_ADOBE_FILE_BYTES, MIN_MEANINGFUL_SHAPES

FORBIDDEN_TEXT_TAGS = {"text", "tspan", "textpath", "tref", "altglyph", "altglyphdef", "glyph"}
FORBIDDEN_UNSAFE_TAGS = {
    "image",
    "script",
    "foreignobject",
    "iframe",
    "object",
    "embed",
    "audio",
    "video",
    "canvas",
    "applet",
}
FORBIDDEN_FILTER_TAGS = {"filter"}
SHAPE_TAGS = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}

HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
LOCAL_URL_RE = re.compile(r"^url\(\s*#[A-Za-z0-9_\-:.]+\s*\)$")
EXTERNAL_URL_RE = re.compile(r"(?:https?:|ftp:|file:|//)", re.IGNORECASE)
DATA_IMAGE_RE = re.compile(r"data\s*:\s*image/", re.IGNORECASE)
CMYK_RE = re.compile(r"(?:device-cmyk|cmyk|icc-color)\s*\(", re.IGNORECASE)
VIEWBOX_RE = re.compile(r"^\s*([-+]?\d*\.?\d+)[\s,]+([-+]?\d*\.?\d+)[\s,]+(\d*\.?\d+)[\s,]+(\d*\.?\d+)\s*$")


@dataclass
class SVGSanitizationResult:
    valid: bool
    optimized_svg: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    shape_count: int = 0
    file_size_bytes: int = 0
    viewbox: str = ""
    width: int = 0
    height: int = 0
    rgb_clean: bool = False
    no_text: bool = False
    no_raster_or_filters: bool = False
    optimizer_used: str = "scour"

    def to_validation_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "rgb_clean": self.rgb_clean,
            "no_text": self.no_text,
            "no_raster_or_filters": self.no_raster_or_filters,
            "shape_count": self.shape_count,
            "file_size_bytes": self.file_size_bytes,
            "viewbox": self.viewbox,
            "width": self.width,
            "height": self.height,
            "optimizer_used": self.optimizer_used,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def _local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def _parse_inline_style(style_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in style_str.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _is_valid_rgb_color(val: str) -> bool:
    v = val.strip()
    vl = v.lower()
    if vl in ("none", "transparent", "currentcolor"):
        return True
    if CMYK_RE.search(v):
        return False
    if HEX_COLOR_RE.match(v):
        return True
    if LOCAL_URL_RE.match(v):
        return True
    # Allow clean rgb(R, G, B) integers 0..255 only if non-broken (scour converts to hex)
    m = re.match(r"^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$", vl)
    if m:
        return all(0 <= int(g) <= 255 for g in m.groups())
    return False


def _is_zero_opacity(val: str) -> bool:
    try:
        return float(val.strip()) <= 0.0
    except ValueError:
        return False


def _optimize_svg_scour(svg_text: str) -> str:
    options = scour.sanitizeOptions(options=None)
    options.remove_metadata = True
    options.remove_descriptive_elements = True
    options.strip_comments = True
    options.strip_xml_prolog = True
    options.enable_viewboxing = False
    options.shorten_ids = False
    options.indent_type = "none"
    options.newlines = False
    options.digits = 2
    options.strip_ids = False
    options.quiet = True
    return scour.scourString(svg_text, options=options)


def _optimize_svg_svgo(svg_text: str) -> str | None:
    svgo_bin = shutil.which("svgo")
    if not svgo_bin:
        return None
    with tempfile.TemporaryDirectory(prefix="asvf_svgo_") as tmp:
        in_file = Path(tmp) / "in.svg"
        out_file = Path(tmp) / "out.svg"
        in_file.write_text(svg_text, encoding="utf-8")
        res = subprocess.run(
            [svgo_bin, "--multipass", "-i", str(in_file), "-o", str(out_file)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if res.returncode == 0 and out_file.exists():
            return out_file.read_text(encoding="utf-8")
    return None


def sanitize_and_validate_svg(
    raw_svg: str,
    expected_width: int | None = None,
    expected_height: int | None = None,
    min_shapes: int = MIN_MEANINGFUL_SHAPES,
    prefer_svgo: bool = False,
) -> SVGSanitizationResult:
    """
    Strictly validate and optimize SVG for Adobe Stock compliance.
    Rejects any SVG with <text>/<tspan>, <image>/data:image, <script>, <foreignObject>,
    <filter>/fe*, external URLs, CMYK/broken colors, hidden layers, malformed XML,
    or fewer than `min_shapes` meaningful shapes.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not raw_svg or not isinstance(raw_svg, str):
        return SVGSanitizationResult(valid=False, errors=["Empty SVG content."])

    # Extract <svg ...>...</svg> block if wrapped in minor whitespace/prolog
    svg_clean_input = raw_svg.strip()

    # Fast raw text check for embedded raster data URI
    if DATA_IMAGE_RE.search(svg_clean_input):
        errors.append("Forbidden embedded raster data URI (data:image/...) detected.")

    # Strict XML parse (no entity expansion, no network, no silent error recovery)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False, remove_comments=True)
    try:
        root = etree.fromstring(svg_clean_input.encode("utf-8"), parser=parser)
    except etree.XMLSyntaxError as exc:
        return SVGSanitizationResult(
            valid=False,
            errors=[f"Malformed SVG XML syntax: {exc}"],
        )

    if _local_name(root.tag) != "svg":
        return SVGSanitizationResult(
            valid=False,
            errors=[f"Root XML element must be <svg>, found <{_local_name(root.tag)}>."],
        )

    no_text = True
    no_raster_or_filters = True
    rgb_clean = True
    shape_count = 0

    for elem in root.iter():
        if not isinstance(elem.tag, str):
            continue
        lname = _local_name(elem.tag)

        # 1. Forbidden text elements
        if lname in FORBIDDEN_TEXT_TAGS:
            no_text = False
            errors.append(f"Forbidden text element <{lname}> detected (Adobe Stock gibberish-text prevention).")

        # 2. Forbidden raster / scripting / foreignObject tags
        if lname in FORBIDDEN_UNSAFE_TAGS:
            no_raster_or_filters = False
            errors.append(f"Forbidden raster/active element <{lname}> detected.")

        # 3. Forbidden raster filters
        if lname in FORBIDDEN_FILTER_TAGS or lname.startswith("fe"):
            no_raster_or_filters = False
            errors.append(f"Forbidden SVG filter element <{lname}> detected.")

        # 4. Inspect attributes & inline styles
        style_map: dict[str, str] = {}
        for attr_k, attr_v in elem.attrib.items():
            ak = _local_name(attr_k)
            av = str(attr_v).strip()

            if ak.startswith("on"):
                no_raster_or_filters = False
                errors.append(f"Forbidden JavaScript event attribute '{ak}' detected.")

            if DATA_IMAGE_RE.search(av):
                no_raster_or_filters = False
                errors.append(f"Forbidden data:image URI in attribute '{ak}'.")

            if ak in ("href", "src", "xlink:href") and EXTERNAL_URL_RE.search(av):
                no_raster_or_filters = False
                errors.append(f"Forbidden external URL '{av}' in attribute '{ak}'.")

            if ak == "filter" and av.lower() != "none":
                no_raster_or_filters = False
                errors.append(f"Forbidden filter attribute '{av}' detected.")

            if ak == "display" and av.lower() == "none":
                errors.append("Hidden element (display='none') detected.")

            if ak == "visibility" and av.lower() in ("hidden", "collapse"):
                errors.append(f"Hidden element (visibility='{av}') detected.")

            if ak in ("opacity", "fill-opacity", "stroke-opacity") and _is_zero_opacity(av):
                errors.append(f"Invisible zero-opacity element ({ak}='{av}') detected.")

            if ak in ("fill", "stroke", "stop-color", "color"):
                if not _is_valid_rgb_color(av):
                    rgb_clean = False
                    errors.append(f"Invalid or non-RGB color '{av}' in attribute '{ak}'.")

            if ak == "style":
                if EXTERNAL_URL_RE.search(av):
                    no_raster_or_filters = False
                    errors.append("Forbidden external URL in inline style.")
                style_map = _parse_inline_style(av)

        # Validate parsed style properties
        if style_map:
            if style_map.get("display", "").lower() == "none":
                errors.append("Hidden element (style display:none) detected.")
            if style_map.get("visibility", "").lower() in ("hidden", "collapse"):
                errors.append("Hidden element (style visibility:hidden) detected.")
            for op_key in ("opacity", "fill-opacity", "stroke-opacity"):
                if op_key in style_map and _is_zero_opacity(style_map[op_key]):
                    errors.append(f"Invisible element (style {op_key}:0) detected.")
            if "filter" in style_map and style_map["filter"].lower() != "none":
                no_raster_or_filters = False
                errors.append(f"Forbidden style filter '{style_map['filter']}' detected.")
            for col_key in ("fill", "stroke", "stop-color", "color"):
                if col_key in style_map and not _is_valid_rgb_color(style_map[col_key]):
                    rgb_clean = False
                    errors.append(f"Invalid or non-RGB color '{style_map[col_key]}' in style '{col_key}'.")

        # 5. Count meaningful geometric shapes
        if lname in SHAPE_TAGS:
            if lname == "path":
                d_val = (elem.get("d") or "").strip()
                if len(d_val) >= 4:
                    shape_count += 1
            else:
                shape_count += 1

    # 6. Check empty <g> groups (remove harmless empty wrapper or reject if no shapes)
    for g_elem in list(root.iter()):
        if isinstance(g_elem.tag, str) and _local_name(g_elem.tag) == "g" and len(g_elem) == 0:
            parent = g_elem.getparent()
            if parent is not None:
                parent.remove(g_elem)
                warnings.append("Removed empty <g> layer.")

    # 7. Validate & enforce viewBox / artboard dimensions
    vb_raw = (root.get("viewBox") or "").strip()
    vb_match = VIEWBOX_RE.match(vb_raw)
    if not vb_match:
        if expected_width and expected_height:
            vb_raw = f"0 0 {expected_width} {expected_height}"
            root.set("viewBox", vb_raw)
            vb_match = VIEWBOX_RE.match(vb_raw)
            warnings.append(f"Normalized missing viewBox to '{vb_raw}'.")
        else:
            errors.append("Missing or invalid SVG viewBox attribute.")

    vb_w = int(round(float(vb_match.group(3)))) if vb_match else 0
    vb_h = int(round(float(vb_match.group(4)))) if vb_match else 0
    if vb_w <= 0 or vb_h <= 0:
        errors.append("SVG viewBox width and height must be positive.")

    if expected_width and expected_height and vb_match:
        if vb_w != expected_width or vb_h != expected_height:
            warnings.append(
                f"ViewBox {vb_w}x{vb_h} differs from expected {expected_width}x{expected_height}."
            )
        root.set("width", str(vb_w))
        root.set("height", str(vb_h))
    elif vb_match:
        root.set("width", str(vb_w))
        root.set("height", str(vb_h))

    # 8. Geometric richness check
    if shape_count < min_shapes:
        errors.append(
            f"Insufficient geometric richness: found {shape_count} shapes, minimum required is {min_shapes}."
        )

    # Deduplicate error messages while preserving order
    unique_errors = list(dict.fromkeys(errors))
    if unique_errors:
        return SVGSanitizationResult(
            valid=False,
            errors=unique_errors,
            warnings=warnings,
            shape_count=shape_count,
            viewbox=vb_raw,
            width=vb_w,
            height=vb_h,
            rgb_clean=rgb_clean,
            no_text=no_text,
            no_raster_or_filters=no_raster_or_filters,
        )

    # Serialize and optimize paths & anchor points with scour (or svgo if requested & available)
    serialized = etree.tostring(root, encoding="unicode")
    optimizer_used = "scour"
    optimized = serialized
    try:
        if prefer_svgo:
            svgo_out = _optimize_svg_svgo(serialized)
            if svgo_out:
                optimized = svgo_out
                optimizer_used = "svgo"
            else:
                optimized = _optimize_svg_scour(serialized)
        else:
            optimized = _optimize_svg_scour(serialized)
    except Exception as exc:
        warnings.append(f"Optimizer fallback to clean XML ({exc}).")
        optimizer_used = "lxml_clean"
        optimized = serialized

    # Verify optimized SVG re-parses cleanly and meets size cap
    try:
        etree.fromstring(optimized.encode("utf-8"), parser=parser)
    except etree.XMLSyntaxError:
        optimized = serialized
        optimizer_used = "lxml_clean"

    byte_size = len(optimized.encode("utf-8"))
    if byte_size <= 0 or byte_size >= MAX_ADOBE_FILE_BYTES:
        return SVGSanitizationResult(
            valid=False,
            errors=[f"SVG byte size ({byte_size} bytes) violates Adobe Stock 45 MB limit."],
            shape_count=shape_count,
            file_size_bytes=byte_size,
            viewbox=vb_raw,
            width=vb_w,
            height=vb_h,
            rgb_clean=rgb_clean,
            no_text=no_text,
            no_raster_or_filters=no_raster_or_filters,
        )

    return SVGSanitizationResult(
        valid=True,
        optimized_svg=optimized,
        errors=[],
        warnings=warnings,
        shape_count=shape_count,
        file_size_bytes=byte_size,
        viewbox=vb_raw,
        width=vb_w,
        height=vb_h,
        rgb_clean=rgb_clean,
        no_text=no_text,
        no_raster_or_filters=no_raster_or_filters,
        optimizer_used=optimizer_used,
    )
