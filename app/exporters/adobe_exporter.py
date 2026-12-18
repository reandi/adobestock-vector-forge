"""Adobe Stock Batch Exporter: SVG-Only or EPS+JPG packages, UTF-8 CSV (no BOM), Compliance Note, and ZIP."""

from __future__ import annotations

import csv
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import (
    ADOBE_STOCK_CATEGORIES,
    EXPORTS_DIR,
    MAX_ADOBE_FILE_BYTES,
)
from app.database import LedgerDB
from app.exporters.inkscape_converter import convert_svg_to_eps_and_jpg
from app.validators.ip_guard import IPGuard
from app.validators.metadata_validator import normalize_and_validate_metadata

ADOBE_CSV_HEADERS = ["Filename", "Title", "Keywords", "Category", "Releases"]


def _slugify(text: str, max_len: int = 38) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.lower()).strip("_")
    return slug[:max_len].strip("_") or "vector_asset"


def _build_compliance_note(
    batch_name: str,
    export_format: str,
    exported_items: list[dict[str, Any]],
) -> str:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    fmt_desc = (
        "SVG-Only Vector Package (direct .svg upload supported by Adobe Stock)"
        if export_format == "svg_only"
        else "EPS (PostScript Level 2 / EPS 10 compatible) + High-Res sRGB JPG (>= 10 MP) Preview Package"
    )
    lines = [
        "========================================================================",
        "  ADOBE STOCK GENERATIVE AI & TECHNICAL COMPLIANCE NOTE",
        "========================================================================",
        f"Batch Name     : {batch_name}",
        f"Exported At    : {now_str}",
        f"Package Format : {fmt_desc}",
        f"Total Assets   : {len(exported_items)}",
        "",
        "MANDATORY GENERATIVE AI DECLARATION (REQUIRED BY ADOBE STOCK POLICY):",
        "------------------------------------------------------------------------",
        "1. ALL assets in this batch were created with Generative AI assistance.",
        "2. When uploading to the Adobe Stock Contributor Portal, you MUST check",
        '   the checkbox: "Created using generative AI tools" for EVERY asset.',
        "3. Do NOT upload these files as non-AI artwork or omit AI disclosure.",
        "4. Because these are original vector illustrations with no recognizable",
        "   people or private property, the 'Releases' CSV column is left blank.",
        "",
        "UPLOAD WORKFLOW:",
        "------------------------------------------------------------------------",
        "1. Upload the vector files from this folder (or unzip the archive first)",
        "   to https://contributor.stock.adobe.com/",
        "2. For EPS + JPG packages, upload each .eps and matching .jpg together",
        "   (or zip each EPS+JPG pair if preferred by your upload workflow).",
        "3. Upload 'adobe_stock_metadata.csv' via the 'Upload CSV' button in the",
        "   Adobe Stock Contributor Portal to auto-populate Title, Keywords, and",
        "   Category IDs (1-21).",
        "4. Verify that 'Created using generative AI tools' is checked on every",
        "   item before clicking Submit.",
        "",
        "PRE-EXPORT AUTOMATED INTEGRITY & COMPLIANCE SUMMARY:",
        "------------------------------------------------------------------------",
    ]
    for item in exported_items:
        lines.append(
            f"- {item['filename']} | Category {item['category_id']} ({ADOBE_STOCK_CATEGORIES.get(item['category_id'], '')}) "
            f"| Keywords: {item['keyword_count']} | Size: {item['size_kb']} KB"
        )
    lines.append("")
    return "\n".join(lines)


class AdobeStockExporter:
    """Exports approved, unexported assets into Adobe-Stock-compliant batch directories and optional ZIP."""

    def __init__(self, db: LedgerDB, ip_guard: IPGuard, exports_root: Path | None = None) -> None:
        self.db = db
        self.ip_guard = ip_guard
        self.exports_root = exports_root or EXPORTS_DIR
        self.exports_root.mkdir(parents=True, exist_ok=True)

    def export_approved_assets(
        self,
        export_format: str = "svg_only",
        asset_ids: list[str] | None = None,
        create_zip: bool = True,
        batch_label: str | None = None,
    ) -> dict[str, Any]:
        if export_format not in ("svg_only", "eps_jpg"):
            raise ValueError("export_format must be 'svg_only' or 'eps_jpg'.")

        if asset_ids:
            candidates = [self.db.get_asset(aid) for aid in asset_ids]
            approved = [a for a in candidates if a and a["status"] == "approved"]
        else:
            approved = self.db.list_assets(status="approved", limit=500)

        if not approved:
            raise ValueError("No approved unexported assets available to export.")

        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        suffix = _slugify(batch_label, 20) if batch_label else export_format
        batch_name = f"adobe_batch_{ts}_{suffix}"
        batch_dir = self.exports_root / batch_name
        batch_dir.mkdir(parents=True, exist_ok=True)

        csv_rows: list[dict[str, str]] = []
        exported_summary: list[dict[str, Any]] = []
        exported_ids: list[str] = []

        for asset in approved:
            svg_src = Path(asset["svg_path"])
            if not svg_src.exists():
                raise FileNotFoundError(f"Asset SVG missing on disk for {asset['id']}: {svg_src}")

            # Re-validate metadata strictly right before export
            meta = normalize_and_validate_metadata(
                title=asset["title"],
                keywords=asset["keywords"],
                category_id=int(asset["adobe_category_id"]),
                ip_guard=self.ip_guard,
                strict=False,
            )
            if not meta.valid:
                raise ValueError(
                    f"Asset {asset['id']} metadata failed Adobe Stock check: {'; '.join(meta.errors)}"
                )

            base_stem = f"asvf_{asset['id']}_{_slugify(asset['category_key'], 24)}"

            if export_format == "svg_only":
                dest_svg = batch_dir / f"{base_stem}.svg"
                shutil.copy2(svg_src, dest_svg)
                fsize = dest_svg.stat().st_size
                if fsize <= 0 or fsize >= MAX_ADOBE_FILE_BYTES:
                    raise RuntimeError(f"Exported SVG {dest_svg.name} failed size integrity check ({fsize} bytes).")
                csv_filename = dest_svg.name
                exported_summary.append(
                    {
                        "asset_id": asset["id"],
                        "filename": dest_svg.name,
                        "category_id": meta.category_id,
                        "keyword_count": len(meta.keywords),
                        "size_kb": round(fsize / 1024.0, 1),
                    }
                )
            else:
                dest_eps = batch_dir / f"{base_stem}.eps"
                dest_jpg = batch_dir / f"{base_stem}.jpg"
                conv = convert_svg_to_eps_and_jpg(
                    svg_path=svg_src,
                    out_eps_path=dest_eps,
                    out_jpg_path=dest_jpg,
                    aspect_ratio=asset["aspect_ratio"],
                )
                csv_filename = dest_eps.name
                exported_summary.append(
                    {
                        "asset_id": asset["id"],
                        "filename": f"{dest_eps.name} + {dest_jpg.name} ({conv.jpg_width}x{conv.jpg_height}, {conv.megapixels}MP)",
                        "category_id": meta.category_id,
                        "keyword_count": len(meta.keywords),
                        "size_kb": round((conv.eps_size_bytes + conv.jpg_size_bytes) / 1024.0, 1),
                    }
                )

            csv_rows.append(
                {
                    "Filename": csv_filename,
                    "Title": meta.title,
                    "Keywords": ", ".join(meta.keywords),
                    "Category": str(meta.category_id),
                    "Releases": "",
                }
            )
            exported_ids.append(asset["id"])

        # Write official Adobe Stock CSV (UTF-8 WITHOUT BOM)
        csv_path = batch_dir / "adobe_stock_metadata.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as cf:
            writer = csv.DictWriter(cf, fieldnames=ADOBE_CSV_HEADERS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(csv_rows)

        # Write mandatory Generative AI Compliance Note
        note_path = batch_dir / "UPLOAD_COMPLIANCE_NOTE.txt"
        note_path.write_text(
            _build_compliance_note(batch_name, export_format, exported_summary),
            encoding="utf-8",
        )

        # Optional ZIP archive bundling everything in the batch folder
        zip_path: Path | None = None
        if create_zip:
            zip_path = self.exports_root / f"{batch_name}.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for file_path in sorted(batch_dir.iterdir()):
                    if file_path.is_file():
                        zf.write(file_path, arcname=file_path.name)

        # Record batch in SQLite ledger & lock exported assets so no double export can happen
        batch_record = self.db.record_export_batch(
            batch_name=batch_name,
            export_format=export_format,
            asset_ids=exported_ids,
            output_dir=str(batch_dir),
            csv_path=str(csv_path),
            compliance_note_path=str(note_path),
            zip_path=str(zip_path) if zip_path else None,
        )

        return {
            "batch": batch_record,
            "exported_assets": exported_summary,
            "csv_path": str(csv_path),
            "compliance_note_path": str(note_path),
            "zip_path": str(zip_path) if zip_path else None,
        }
