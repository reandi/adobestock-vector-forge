"""Comprehensive automated test suite for AdobeStock Vector Forge."""

from __future__ import annotations

import csv
import zipfile
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import ADOBE_STOCK_CATEGORIES, MIN_JPG_MEGAPIXELS
from app.database import LedgerDB
from app.engines.calendar_engine import CalendarEngine
from app.engines.concept_matrix import ConceptMatrix
from app.engines.procedural_composer import compose_svg_from_blueprint
from app.exporters.adobe_exporter import ADOBE_CSV_HEADERS, AdobeStockExporter
from app.exporters.inkscape_converter import check_inkscape_available
from app.validators.ip_guard import IPGuard
from app.validators.metadata_validator import normalize_and_validate_metadata
from app.validators.svg_sanitizer import sanitize_and_validate_svg
from app.validators.visual_dedup import (
    check_visual_uniqueness,
    compute_image_hashes,
    render_svg_to_png,
)


def _make_clean_svg(color_a: str = "#0F4C5C", color_b: str = "#E9C46A", variant: int = 0) -> str:
    """Build a valid Adobe-Stock-compliant RGB vector SVG with >= 10 meaningful shapes."""
    shift = variant * 180
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3000 2000" width="3000" height="2000">
  <g id="bg">
    <rect x="0" y="0" width="3000" height="2000" fill="#F4F7F9" />
  </g>
  <g id="art">
    <circle cx="{600 + shift}" cy="550" r="260" fill="{color_b}" />
    <path d="M 0 1200 C 800 900, 1800 1400, 3000 1100 L 3000 2000 L 0 2000 Z" fill="{color_a}" />
    <path d="M 0 1450 C 900 1250, 2000 1650, 3000 1400 L 3000 2000 L 0 2000 Z" fill="#2A9D8F" />
    <rect x="{1200 + shift}" y="600" width="320" height="620" rx="40" fill="#1D2D44" />
    <rect x="{1620 - shift}" y="760" width="280" height="460" rx="32" fill="{color_b}" />
    <polygon points="400,1500 540,1150 680,1500" fill="#CBE8E6" />
    <polygon points="2100,1550 2260,1180 2420,1550" fill="#CBE8E6" />
    <circle cx="2400" cy="420" r="140" fill="none" stroke="{color_a}" stroke-width="14" />
    <circle cx="2400" cy="420" r="90" fill="none" stroke="{color_b}" stroke-width="10" />
    <line x1="200" y1="220" x2="720" y2="220" stroke="#1D2D44" stroke-width="12" stroke-linecap="round" />
  </g>
</svg>"""


# ======================================================================
# 1. CALENDAR ENGINE TESTS (2-3 MONTHS / 60-90 DAYS LEAD-TIME)
# ======================================================================
class TestCalendarEngine:
    def test_selects_halloween_from_mid_august(self) -> None:
        cal = CalendarEngine()
        # Aug 15 + 77 days = Oct 31 (Halloween) -> right inside 60..90 days
        schedule = cal.get_seasonal_schedule(reference_date=date(2026, 8, 15), min_days=60, max_days=90)
        active_ids = [ev["id"] for ev in schedule["active_window_events"]]
        assert "halloween" in active_ids
        halloween = next(ev for ev in schedule["active_window_events"] if ev["id"] == "halloween")
        assert 60 <= halloween["days_until"] <= 90

    def test_selects_christmas_from_early_october(self) -> None:
        cal = CalendarEngine()
        # Oct 10 + 76 days = Dec 25 (Christmas)
        schedule = cal.get_seasonal_schedule(reference_date=date(2026, 10, 10), min_days=60, max_days=90)
        active_ids = [ev["id"] for ev in schedule["active_window_events"]]
        assert "christmas_winter" in active_ids

    def test_selects_ramadan_eid_from_mid_december_2026(self) -> None:
        cal = CalendarEngine()
        # Dec 18, 2026 -> Eid 2027 is 2027-03-10 (82 days ahead)
        schedule = cal.get_seasonal_schedule(reference_date=date(2026, 12, 18), min_days=60, max_days=90)
        active_ids = [ev["id"] for ev in schedule["active_window_events"]]
        assert "ramadan_eid" in active_ids

    def test_selects_spring_earth_day_from_february(self) -> None:
        cal = CalendarEngine()
        # Feb 10 + 71 days = Apr 22 (Spring & Earth Day)
        schedule = cal.get_seasonal_schedule(reference_date=date(2026, 2, 10), min_days=60, max_days=90)
        active_ids = [ev["id"] for ev in schedule["active_window_events"]]
        assert "spring_earth_day" in active_ids

    def test_batch_slot_ratio_70_30(self) -> None:
        cal = CalendarEngine()
        slots = cal.plan_batch_slots(total_count=10, evergreen_ratio=70, reference_date=date(2026, 8, 15))
        assert len(slots) == 10
        ev_count = sum(1 for s in slots if s["theme_type"] == "evergreen")
        sea_count = sum(1 for s in slots if s["theme_type"] == "seasonal")
        assert ev_count == 7
        assert sea_count == 3


# ======================================================================
# 2. STRICT SVG SANITIZER & IP GUARD TESTS
# ======================================================================
class TestSVGSanitizerAndIPGuard:
    def test_accepts_clean_rgb_svg_and_optimizes(self) -> None:
        svg = _make_clean_svg()
        res = sanitize_and_validate_svg(svg, expected_width=3000, expected_height=2000)
        assert res.valid is True, f"Expected valid SVG, got errors: {res.errors}"
        assert res.rgb_clean is True
        assert res.no_text is True
        assert res.no_raster_or_filters is True
        assert res.shape_count >= 10
        assert res.file_size_bytes > 0
        assert "<svg" in res.optimized_svg

    def test_rejects_text_and_tspan_elements(self) -> None:
        bad_svg = _make_clean_svg().replace(
            "</svg>",
            '<text x="100" y="100" fill="#111111"><tspan>Gibberish</tspan></text></svg>',
        )
        res = sanitize_and_validate_svg(bad_svg)
        assert res.valid is False
        assert res.no_text is False
        assert any("text" in e.lower() for e in res.errors)

    def test_rejects_embedded_raster_image_and_data_uri(self) -> None:
        bad_svg = _make_clean_svg().replace(
            "</svg>",
            '<image x="0" y="0" width="100" height="100" href="data:image/png;base64,AAAA" /></svg>',
        )
        res = sanitize_and_validate_svg(bad_svg)
        assert res.valid is False
        assert res.no_raster_or_filters is False
        assert any("image" in e.lower() or "raster" in e.lower() for e in res.errors)

    def test_rejects_filter_and_fegaussianblur(self) -> None:
        bad_svg = _make_clean_svg().replace(
            "</svg>",
            '<defs><filter id="b"><feGaussianBlur stdDeviation="8" /></filter></defs></svg>',
        )
        res = sanitize_and_validate_svg(bad_svg)
        assert res.valid is False
        assert res.no_raster_or_filters is False
        assert any("filter" in e.lower() for e in res.errors)

    def test_rejects_script_foreignobject_and_external_url(self) -> None:
        bad_svg = _make_clean_svg().replace(
            "</svg>",
            '<script>alert(1)</script><foreignObject width="10" height="10" />'
            '<a href="https://evil.example/a"><rect x="1" y="1" width="5" height="5" fill="#000000" /></a></svg>',
        )
        res = sanitize_and_validate_svg(bad_svg)
        assert res.valid is False
        assert any("script" in e.lower() for e in res.errors)
        assert any("foreignobject" in e.lower() for e in res.errors)
        assert any("external url" in e.lower() for e in res.errors)

    def test_rejects_hidden_elements_and_cmyk(self) -> None:
        bad_svg = _make_clean_svg().replace(
            "</svg>",
            '<rect x="10" y="10" width="50" height="50" display="none" fill="cmyk(0,100,100,0)" /></svg>',
        )
        res = sanitize_and_validate_svg(bad_svg)
        assert res.valid is False
        assert res.rgb_clean is False
        assert any("hidden" in e.lower() or "display" in e.lower() for e in res.errors)

    def test_rejects_malformed_xml(self) -> None:
        res = sanitize_and_validate_svg("<svg><rect x='0' unclosed></svg>")
        assert res.valid is False
        assert any("xml" in e.lower() for e in res.errors)

    def test_rejects_too_few_shapes(self) -> None:
        sparse = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3000 2000"><rect width="3000" height="2000" fill="#FFFFFF"/><circle cx="500" cy="500" r="100" fill="#000000"/></svg>'
        res = sanitize_and_validate_svg(sparse)
        assert res.valid is False
        assert any("richness" in e.lower() for e in res.errors)

    def test_ip_guard_blocks_brands_artists_and_characters(self) -> None:
        guard = IPGuard()
        clean_ok, _ = guard.is_clean("Minimalist geometric green solar energy hills vector illustration")
        assert clean_ok is True

        for bad_text in (
            "Modern Nike sneaker icon vector",
            "Minimalist portrait in the style of Picasso",
            "Cute Pikachu lightning vector badge",
            "Official US dollar bill banknote vector",
        ):
            is_ok, hits = guard.is_clean(bad_text)
            assert is_ok is False, f"Expected IP violation for: {bad_text}"
            assert len(hits) >= 1


# ======================================================================
# 3. 3-LAYER ANTI-DUPLICATE ENGINE TESTS (SQLITE + BLACKLIST + PHASH)
# ======================================================================
class TestThreeLayerUniqueness:
    def test_sqlite_hash_permanent_blacklist_and_visual_phash_blocking(self, tmp_path: Path) -> None:
        db = LedgerDB(tmp_path / "test_history.db")
        cal = CalendarEngine()
        guard = IPGuard()
        matrix = ConceptMatrix(cal, db, guard)

        slots = cal.plan_batch_slots(total_count=2, evergreen_ratio=100)
        concept = matrix.sample_unique_concept(slot=slots[0])

        # Compose SVG & render PNG to get real pHash/dHash
        composed = compose_svg_from_blueprint(concept, None)
        san = sanitize_and_validate_svg(composed["svg"], concept.svg_width, concept.svg_height)
        assert san.valid is True

        svg_path = tmp_path / "asset1.svg"
        png_path = tmp_path / "asset1.png"
        svg_path.write_text(san.optimized_svg, encoding="utf-8")
        render_svg_to_png(svg_path, png_path, width=512)
        phash, dhash = compute_image_hashes(png_path)

        # Insert asset into DB
        asset = db.insert_asset(
            {
                "id": "testasset01",
                "concept_hash": concept.concept_hash,
                "concept_key": concept.concept_key,
                "mode": "hybrid_blueprint",
                "theme_type": concept.theme_type,
                "category_key": concept.category_key,
                "season_event": concept.season_event,
                "subject": concept.subject,
                "composition": concept.composition_label,
                "style": concept.style_label,
                "palette_name": concept.palette["name"],
                "aspect_ratio": concept.aspect_ratio,
                "svg_width": san.width,
                "svg_height": san.height,
                "svg_path": str(svg_path),
                "preview_png_path": str(png_path),
                "phash": phash,
                "dhash": dhash,
                "min_hamming_distance": 64,
                "title": "Modern minimalist geometric vector illustration for business strategy",
                "keywords": [f"kw{i}" for i in range(35)],
                "adobe_category_id": 3,
                "status": "pending",
                "path_count": san.shape_count,
                "file_size_bytes": san.file_size_bytes,
                "validation": san.to_validation_dict(),
            }
        )

        # Layer 2 check: exact concept_hash is blocked immediately
        used, reason = db.is_concept_hash_used(concept.concept_hash)
        assert used is True
        assert "existing_asset" in reason

        # Layer 3 check: identical visual image is rejected with Hamming distance == 0
        vcheck = check_visual_uniqueness(phash, dhash, db.get_all_visual_hashes(), threshold=10)
        assert vcheck.is_duplicate is True
        assert vcheck.min_distance == 0

        # Reject & Permanently Blacklist the asset (deletes staging files too)
        db.reject_and_blacklist_asset(asset["id"], delete_files=True)
        assert not svg_path.exists()
        assert not png_path.exists()

        # Verify permanent_blacklist STILL blocks both concept_hash AND visual hash forever!
        used_after, reason_after = db.is_concept_hash_used(concept.concept_hash)
        assert used_after is True
        assert "permanent_blacklist:user_rejected" == reason_after

        vcheck_after = check_visual_uniqueness(phash, dhash, db.get_all_visual_hashes(), threshold=10)
        assert vcheck_after.is_duplicate is True
        assert vcheck_after.min_distance == 0
        assert "blacklist" in vcheck_after.matched_source or "asset:rejected" in vcheck_after.matched_source


# ======================================================================
# 4. INKSCAPE CLI EXPORTER (EPS + JPG >= 10 MP) & ADOBE STOCK CSV TESTS
# ======================================================================
class TestAdobeStockExporterAndInkscape:
    def test_eps_jpg_export_csv_headers_keywords_and_compliance_note(self, tmp_path: Path) -> None:
        ink_ok, ink_info = check_inkscape_available()
        assert ink_ok is True, f"Inkscape CLI must be installed for full pipeline test: {ink_info}"

        db = LedgerDB(tmp_path / "export_test.db")
        guard = IPGuard()
        cal = CalendarEngine()
        matrix = ConceptMatrix(cal, db, guard)
        exporter = AdobeStockExporter(db=db, ip_guard=guard, exports_root=tmp_path / "exports")

        slots = cal.plan_batch_slots(total_count=1, evergreen_ratio=100)
        concept = matrix.sample_unique_concept(slot=slots[0], allowed_ratios=["3:2"])
        composed = compose_svg_from_blueprint(concept, None)
        san = sanitize_and_validate_svg(composed["svg"], concept.svg_width, concept.svg_height)
        assert san.valid is True

        meta = normalize_and_validate_metadata(
            title=composed["title"],
            keywords=composed["keywords"],
            category_id=composed["category_id"],
            ip_guard=guard,
            core_keywords=concept.core_keywords,
            fallback_keywords=concept.secondary_keywords,
        )
        assert meta.valid is True
        assert 30 <= len(meta.keywords) <= 45
        assert len(meta.title) <= 190
        assert meta.category_id in ADOBE_STOCK_CATEGORIES

        svg_path = tmp_path / "staging.svg"
        png_path = tmp_path / "staging.png"
        svg_path.write_text(san.optimized_svg, encoding="utf-8")
        render_svg_to_png(svg_path, png_path, width=512)
        phash, dhash = compute_image_hashes(png_path)

        db.insert_asset(
            {
                "id": "exp00001",
                "concept_hash": concept.concept_hash,
                "concept_key": concept.concept_key,
                "mode": "hybrid_blueprint",
                "theme_type": concept.theme_type,
                "category_key": concept.category_key,
                "season_event": concept.season_event,
                "subject": concept.subject,
                "composition": concept.composition_label,
                "style": concept.style_label,
                "palette_name": concept.palette["name"],
                "aspect_ratio": "3:2",
                "svg_width": san.width,
                "svg_height": san.height,
                "svg_path": str(svg_path),
                "preview_png_path": str(png_path),
                "phash": phash,
                "dhash": dhash,
                "min_hamming_distance": 64,
                "title": meta.title,
                "keywords": meta.keywords,
                "adobe_category_id": meta.category_id,
                "status": "approved",
                "path_count": san.shape_count,
                "file_size_bytes": san.file_size_bytes,
                "validation": san.to_validation_dict(),
            }
        )

        # Export EPS + JPG Package via Inkscape CLI
        result = exporter.export_approved_assets(
            export_format="eps_jpg",
            create_zip=True,
            batch_label="pytest_eps",
        )

        batch = result["batch"]
        out_dir = Path(batch["output_dir"])
        csv_path = Path(result["csv_path"])
        note_path = Path(result["compliance_note_path"])
        zip_path = Path(result["zip_path"])

        assert out_dir.exists()
        assert csv_path.exists()
        assert note_path.exists()
        assert zip_path.exists()

        # Verify UTF-8 WITHOUT BOM
        raw_csv_bytes = csv_path.read_bytes()
        assert not raw_csv_bytes.startswith(b"\xef\xbb\xbf"), "CSV must be UTF-8 without BOM"

        # Verify exact Adobe Stock CSV headers & content rules
        with csv_path.open("r", encoding="utf-8", newline="") as cf:
            reader = csv.DictReader(cf)
            assert reader.fieldnames == ADOBE_CSV_HEADERS
            rows = list(reader)
            assert len(rows) == 1
            row = rows[0]
            assert row["Filename"].endswith(".eps")
            assert 10 <= len(row["Title"]) <= 190
            kws = [k.strip() for k in row["Keywords"].split(",") if k.strip()]
            assert 30 <= len(kws) <= 45
            assert len(kws) == len(set(kws)), "Keywords must be deduplicated"
            assert int(row["Category"]) in ADOBE_STOCK_CATEGORIES
            assert row["Releases"] == ""

        # Verify EPS file integrity
        eps_file = out_dir / rows[0]["Filename"]
        jpg_file = eps_file.with_suffix(".jpg")
        assert eps_file.exists() and eps_file.stat().st_size > 0
        assert b"%!PS-Adobe" in eps_file.read_bytes()[:64]

        # Verify JPG preview integrity (RGB, >= 10 MP, e.g., 4500x3000)
        assert jpg_file.exists() and jpg_file.stat().st_size > 0
        with Image.open(jpg_file) as im:
            assert im.mode == "RGB"
            w, h = im.size
            assert w * h >= MIN_JPG_MEGAPIXELS
            assert (w, h) == (4500, 3000)

        # Verify compliance note contains Generative AI disclosure instructions
        note_text = note_path.read_text(encoding="utf-8")
        assert "Created using generative AI tools" in note_text

        # Verify ZIP contains all exported files
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            assert eps_file.name in names
            assert jpg_file.name in names
            assert "adobe_stock_metadata.csv" in names
            assert "UPLOAD_COMPLIANCE_NOTE.txt" in names

        # Verify double-export prevention (asset is now 'exported', not 'approved')
        with pytest.raises(ValueError, match="No approved unexported assets"):
            exporter.export_approved_assets(export_format="svg_only")


# ======================================================================
# 5. FASTAPI ENDPOINTS SMOKE TEST
# ======================================================================
def test_fastapi_dashboard_and_api_endpoints() -> None:
    from app.main import app

    client = TestClient(app)
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "AdobeStock Vector Forge" in r_home.text

    r_status = client.get("/api/system/status")
    assert r_status.status_code == 200
    data = r_status.json()
    assert data["status"] == "ok"
    assert data["inkscape_available"] is True
    assert len(data["adobe_categories"]) == 21

    r_cal = client.get("/api/calendar?ref_date=2026-08-15")
    assert r_cal.status_code == 200
    cal_data = r_cal.json()
    assert any(ev["id"] == "halloween" for ev in cal_data["schedule"]["active_window_events"])

    r_ip = client.post("/api/ip-blacklist/test", json={"text": "Minimalist Adidas logo"})
    assert r_ip.status_code == 200
    assert r_ip.json()["clean"] is False


@pytest.mark.asyncio
async def test_batch_runner_end_to_end_multi_asset_and_svg_export(tmp_path: Path) -> None:
    from app.engines.batch_runner import BatchRunner

    db = LedgerDB(tmp_path / "e2e_batch.db")
    cal = CalendarEngine()
    guard = IPGuard()
    runner = BatchRunner(db=db, calendar_engine=cal, ip_guard=guard, staging_dir=tmp_path / "staging")
    exporter = AdobeStockExporter(db=db, ip_guard=guard, exports_root=tmp_path / "exports")

    job = runner.start_batch(
        count=5,
        evergreen_ratio=60,
        mode="hybrid_blueprint",
        aspect_ratios=["3:2", "16:9", "1:1"],
    )
    # Wait for background asyncio task to finish
    task = runner._active_tasks.get(job["id"])
    assert task is not None
    await task

    finished = db.get_job(job["id"])
    assert finished is not None
    assert finished["status"] == "completed"
    assert finished["accepted_count"] == 5

    assets = db.list_assets(status="pending")
    assert len(assets) == 5
    # Every asset has a unique concept_hash and valid pHash/dHash
    assert len({a["concept_hash"] for a in assets}) == 5
    for a in assets:
        assert a["path_count"] >= 8
        assert 30 <= len(a["keywords"]) <= 45
        assert Path(a["svg_path"]).exists()

    # Regenerate 1 asset -> old one must be permanently blacklisted & replaced by a fresh unique asset
    old_id = assets[0]["id"]
    old_hash = assets[0]["concept_hash"]
    replacement = await runner.regenerate_single_asset(old_id)
    assert replacement["id"] != old_id
    assert replacement["concept_hash"] != old_hash
    used, reason = db.is_concept_hash_used(old_hash)
    assert used is True
    assert reason == "permanent_blacklist:user_rejected"

    # Approve all pending assets & export SVG-only package
    pending_now = db.list_assets(status="pending")
    assert len(pending_now) == 5
    for a in pending_now:
        db.set_asset_status(a["id"], "approved")

    res = exporter.export_approved_assets(export_format="svg_only", create_zip=True, batch_label="e2e_svg")
    assert res["batch"]["asset_count"] == 5
    assert Path(res["zip_path"]).exists()
    assert len(db.list_assets(status="exported")) == 5

