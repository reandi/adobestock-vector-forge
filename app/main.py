"""FastAPI application for AdobeStock Vector Forge (runs locally at http://127.0.0.1:8080)."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import (
    ADOBE_STOCK_CATEGORIES,
    EXPORTS_DIR,
    STATIC_DIR,
    get_public_settings,
    get_settings,
    save_settings,
)
from app.database import LedgerDB
from app.engines.batch_runner import BatchRunner
from app.engines.calendar_engine import CalendarEngine
from app.exporters.adobe_exporter import AdobeStockExporter
from app.exporters.inkscape_converter import check_inkscape_available
from app.validators.ip_guard import IPGuard
from app.validators.metadata_validator import normalize_and_validate_metadata

# Singleton service instances
db = LedgerDB()
calendar_engine = CalendarEngine()
ip_guard = IPGuard()
batch_runner = BatchRunner(db=db, calendar_engine=calendar_engine, ip_guard=ip_guard)
exporter = AdobeStockExporter(db=db, ip_guard=ip_guard)

app = FastAPI(
    title="AdobeStock Vector Forge",
    description="Local $0 AI Vector Production, 3-Layer Uniqueness & Adobe Stock Compliance Workbench",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ----------------------------------------------------------------------
# Request Schemas
# ----------------------------------------------------------------------
class BatchStartRequest(BaseModel):
    count: int = Field(default=10, ge=1, le=50)
    evergreen_ratio: int = Field(default=70, ge=0, le=100)
    mode: str = Field(default="hybrid_blueprint")
    aspect_ratios: list[str] = Field(default_factory=lambda: ["3:2", "16:9", "1:1"])
    styles: list[str] = Field(default_factory=list)


class AssetMetadataUpdate(BaseModel):
    title: str | None = None
    keywords: list[str] | str | None = None
    adobe_category_id: int | None = None


class ExportRequest(BaseModel):
    export_format: str = Field(default="svg_only")
    asset_ids: list[str] | None = None
    create_zip: bool = Field(default=True)
    batch_label: str | None = None


class SettingsUpdateRequest(BaseModel):
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    ai_provider: str | None = None
    ai_rpm_limit: int | None = Field(default=None, ge=1, le=60)
    openai_compat_base_url: str | None = None
    openai_compat_api_key: str | None = None
    openai_compat_model: str | None = None
    phash_threshold: int | None = Field(default=None, ge=0, le=32)
    seasonal_lead_min_days: int | None = Field(default=None, ge=1, le=180)
    seasonal_lead_max_days: int | None = Field(default=None, ge=7, le=240)


class IPBlacklistUpdate(BaseModel):
    version: str = "1.0"
    description: str = ""
    categories: dict[str, list[str]]
    custom_terms: list[str] = Field(default_factory=list)


class IPTestRequest(BaseModel):
    text: str


# ----------------------------------------------------------------------
# UI Entrypoint
# ----------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def serve_dashboard() -> HTMLResponse:
    index_file = STATIC_DIR / "index.html"
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


# ----------------------------------------------------------------------
# System Health, Calendar & Matrix Metadata
# ----------------------------------------------------------------------
@app.get("/api/system/status")
async def system_status() -> dict[str, Any]:
    inkscape_ok, inkscape_info = check_inkscape_available()
    return {
        "status": "ok",
        "inkscape_available": inkscape_ok,
        "inkscape_info": inkscape_info,
        "rsvg_available": bool(shutil.which("rsvg-convert")),
        "svgo_available": bool(shutil.which("svgo")),
        "stats": db.get_stats(),
        "settings": get_public_settings(),
        "adobe_categories": ADOBE_STOCK_CATEGORIES,
    }


@app.get("/api/calendar")
async def get_calendar(ref_date: str | None = Query(default=None)) -> dict[str, Any]:
    settings = get_settings()
    parsed_date = date.fromisoformat(ref_date) if ref_date else None
    schedule = calendar_engine.get_seasonal_schedule(
        reference_date=parsed_date,
        min_days=settings["seasonal_lead_min_days"],
        max_days=settings["seasonal_lead_max_days"],
    )
    return {
        "schedule": schedule,
        "evergreen_themes": calendar_engine.get_evergreen_themes(),
        "dimensions": calendar_engine.get_matrix_dimensions(),
    }


# ----------------------------------------------------------------------
# Batch Generation & SSE Real-time Stream
# ----------------------------------------------------------------------
@app.post("/api/jobs/start")
async def start_batch_job(req: BatchStartRequest) -> dict[str, Any]:
    job = batch_runner.start_batch(
        count=req.count,
        evergreen_ratio=req.evergreen_ratio,
        mode=req.mode,
        aspect_ratios=req.aspect_ratios,
        styles=req.styles,
    )
    return {"job": job}


@app.get("/api/jobs")
async def list_jobs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"jobs": db.list_jobs(limit=limit)}


@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str) -> dict[str, Any]:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": job, "logs": batch_runner.get_job_logs(job_id)}


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str) -> dict[str, Any]:
    cancelled = batch_runner.cancel_job(job_id)
    return {"cancelled": cancelled, "job_id": job_id}


@app.get("/api/jobs/{job_id}/stream")
async def stream_job_events(job_id: str) -> StreamingResponse:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return StreamingResponse(
        batch_runner.subscribe(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ----------------------------------------------------------------------
# Curation Gallery & Asset Management
# ----------------------------------------------------------------------
@app.get("/api/assets")
async def list_assets(
    status: str | None = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
) -> dict[str, Any]:
    if status == "all":
        assets = db.list_assets(status=None, limit=limit, exclude_rejected=True)
    elif status:
        assets = db.list_assets(status=status, limit=limit)
    else:
        assets = db.list_assets(status=None, limit=limit, exclude_rejected=True)
    return {"assets": assets, "stats": db.get_stats()}


@app.get("/api/assets/{asset_id}/svg")
async def serve_asset_svg(asset_id: str) -> FileResponse:
    asset = db.get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    p = Path(asset["svg_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="SVG file missing on disk")
    return FileResponse(p, media_type="image/svg+xml")


@app.get("/api/assets/{asset_id}/preview")
async def serve_asset_preview(asset_id: str) -> FileResponse:
    asset = db.get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    p = Path(asset["preview_png_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="Preview PNG missing on disk")
    return FileResponse(p, media_type="image/png")


@app.patch("/api/assets/{asset_id}")
async def update_asset_metadata(asset_id: str, req: AssetMetadataUpdate) -> dict[str, Any]:
    asset = db.get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset["status"] == "exported":
        raise HTTPException(status_code=400, detail="Exported assets are locked and cannot be modified.")

    new_title = req.title if req.title is not None else asset["title"]
    new_kw = req.keywords if req.keywords is not None else asset["keywords"]
    new_cat = req.adobe_category_id if req.adobe_category_id is not None else asset["adobe_category_id"]

    meta = normalize_and_validate_metadata(
        title=new_title,
        keywords=new_kw,
        category_id=new_cat,
        ip_guard=ip_guard,
        strict=True,
    )
    if not meta.valid:
        raise HTTPException(status_code=422, detail="; ".join(meta.errors))

    updated = db.update_asset_metadata(
        asset_id=asset_id,
        title=meta.title,
        keywords=meta.keywords,
        adobe_category_id=meta.category_id,
    )
    return {"asset": updated, "warnings": meta.warnings}


@app.post("/api/assets/{asset_id}/approve")
async def approve_asset(asset_id: str) -> dict[str, Any]:
    asset = db.get_asset(asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset["status"] == "exported":
        raise HTTPException(status_code=400, detail="Asset has already been exported.")
    if asset["status"] == "rejected":
        raise HTTPException(status_code=400, detail="Rejected assets are permanently blacklisted.")

    meta = normalize_and_validate_metadata(
        title=asset["title"],
        keywords=asset["keywords"],
        category_id=asset["adobe_category_id"],
        ip_guard=ip_guard,
        strict=True,
    )
    if not meta.valid:
        raise HTTPException(status_code=422, detail=f"Metadata error before approval: {'; '.join(meta.errors)}")

    updated = db.set_asset_status(asset_id, "approved")
    return {"asset": updated, "stats": db.get_stats()}


@app.post("/api/assets/{asset_id}/reject")
async def reject_and_blacklist_asset(asset_id: str) -> dict[str, Any]:
    asset = db.reject_and_blacklist_asset(asset_id, delete_files=True)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"asset": asset, "stats": db.get_stats()}


@app.post("/api/assets/{asset_id}/regenerate")
async def regenerate_asset(asset_id: str) -> dict[str, Any]:
    try:
        replacement = await batch_runner.regenerate_single_asset(asset_id)
        return {"asset": replacement, "replaced_id": asset_id, "stats": db.get_stats()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ----------------------------------------------------------------------
# Export & Batch History
# ----------------------------------------------------------------------
@app.post("/api/exports/create")
async def create_export_batch(req: ExportRequest) -> dict[str, Any]:
    try:
        result = exporter.export_approved_assets(
            export_format=req.export_format,
            asset_ids=req.asset_ids,
            create_zip=req.create_zip,
            batch_label=req.batch_label,
        )
        return {**result, "stats": db.get_stats()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/exports")
async def list_export_batches() -> dict[str, Any]:
    return {
        "batches": db.list_export_batches(limit=50),
        "approved_ready": db.list_assets(status="approved", limit=500),
    }


@app.get("/api/exports/{batch_id}/download/{artifact}")
async def download_export_artifact(batch_id: str, artifact: str) -> FileResponse:
    batch = db.get_export_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Export batch not found")

    if artifact == "zip":
        p = Path(batch.get("zip_path") or "")
        media = "application/zip"
    elif artifact == "csv":
        p = Path(batch.get("csv_path") or "")
        media = "text/csv; charset=utf-8"
    elif artifact == "note":
        p = Path(batch.get("compliance_note_path") or "")
        media = "text/plain; charset=utf-8"
    else:
        raise HTTPException(status_code=400, detail="artifact must be 'zip', 'csv', or 'note'")

    # Guard against path traversal outside EXPORTS_DIR
    resolved = p.resolve()
    if not resolved.exists() or EXPORTS_DIR.resolve() not in resolved.parents:
        raise HTTPException(status_code=404, detail="Export file not found")
    return FileResponse(resolved, media_type=media, filename=resolved.name)


# ----------------------------------------------------------------------
# Settings, IP Blacklist & Permanent Hash Ledger
# ----------------------------------------------------------------------
@app.get("/api/settings")
async def read_settings() -> dict[str, Any]:
    return {"settings": get_public_settings()}


@app.put("/api/settings")
async def update_settings(req: SettingsUpdateRequest) -> dict[str, Any]:
    updated = save_settings(req.model_dump(exclude_none=True))
    return {"settings": updated}


@app.get("/api/ip-blacklist")
async def get_ip_blacklist() -> dict[str, Any]:
    return {"blacklist": ip_guard.get_raw_data()}


@app.put("/api/ip-blacklist")
async def save_ip_blacklist(req: IPBlacklistUpdate) -> dict[str, Any]:
    try:
        saved = ip_guard.save_raw_data(req.model_dump())
        return {"blacklist": saved}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/ip-blacklist/test")
async def test_ip_blacklist(req: IPTestRequest) -> dict[str, Any]:
    clean, hits = ip_guard.is_clean(req.text)
    return {"clean": clean, "violations": hits}


@app.get("/api/permanent-blacklist")
async def get_permanent_blacklist(limit: int = Query(default=150, ge=1, le=500)) -> dict[str, Any]:
    return {"entries": db.list_blacklist(limit=limit)}
