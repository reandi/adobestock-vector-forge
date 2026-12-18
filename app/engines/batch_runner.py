"""Batch Generation Orchestrator with Real-Time SSE Streaming, Mode A / Mode B, and 3-Layer Uniqueness."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from app.config import STAGING_DIR, get_settings
from app.database import LedgerDB
from app.engines.ai_providers import (
    build_blueprint_prompt,
    build_svg_generation_prompt,
    get_active_provider,
)
from app.engines.calendar_engine import CalendarEngine
from app.engines.concept_matrix import ConceptMatrix, ConceptSpec
from app.engines.procedural_composer import compose_svg_from_blueprint
from app.validators.ip_guard import IPGuard
from app.validators.metadata_validator import normalize_and_validate_metadata
from app.validators.svg_sanitizer import sanitize_and_validate_svg
from app.validators.visual_dedup import (
    check_visual_uniqueness,
    compute_image_hashes,
    render_svg_to_png,
)


def _now_hhmmss() -> str:
    return datetime.now().strftime("%H:%M:%S")


class BatchRunner:
    """Runs asynchronous batch generation jobs and broadcasts SSE events to connected dashboards."""

    def __init__(
        self,
        db: LedgerDB,
        calendar_engine: CalendarEngine,
        ip_guard: IPGuard,
        staging_dir: Path | None = None,
    ) -> None:
        self.db = db
        self.calendar = calendar_engine
        self.ip_guard = ip_guard
        self.matrix = ConceptMatrix(calendar_engine, db, ip_guard)
        self.staging_dir = staging_dir or STAGING_DIR
        self.staging_dir.mkdir(parents=True, exist_ok=True)

        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_flags: dict[str, bool] = {}
        self._job_logs: dict[str, list[dict[str, Any]]] = {}
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}

    def _emit(self, job_id: str, event_type: str, payload: dict[str, Any]) -> None:
        entry = {
            "type": event_type,
            "time": _now_hhmmss(),
            **payload,
        }
        self._job_logs.setdefault(job_id, []).append(entry)
        # Keep in-memory ring buffer lightweight for Lubuntu RAM
        if len(self._job_logs[job_id]) > 300:
            self._job_logs[job_id] = self._job_logs[job_id][-250:]
        for q in list(self._subscribers.get(job_id, [])):
            try:
                q.put_nowait(entry)
            except asyncio.QueueFull:
                pass

    def get_job_logs(self, job_id: str) -> list[dict[str, Any]]:
        return list(self._job_logs.get(job_id, []))

    async def subscribe(self, job_id: str) -> AsyncIterator[str]:
        """Async generator yielding Server-Sent Events (SSE) lines for a given job_id."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers.setdefault(job_id, []).append(queue)
        try:
            # Replay existing log buffer first
            for past in self.get_job_logs(job_id):
                yield f"data: {json.dumps(past, ensure_ascii=False)}\n\n"

            job = self.db.get_job(job_id)
            if job and job["status"] in ("completed", "failed", "cancelled"):
                yield f"data: {json.dumps({'type': 'done', 'job': job}, ensure_ascii=False)}\n\n"
                return

            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    if ev.get("type") == "done":
                        break
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    job = self.db.get_job(job_id)
                    if job and job["status"] in ("completed", "failed", "cancelled"):
                        yield f"data: {json.dumps({'type': 'done', 'job': job}, ensure_ascii=False)}\n\n"
                        break
        finally:
            subs = self._subscribers.get(job_id, [])
            if queue in subs:
                subs.remove(queue)

    def start_batch(
        self,
        count: int = 10,
        evergreen_ratio: int = 70,
        mode: str = "hybrid_blueprint",
        aspect_ratios: list[str] | None = None,
        styles: list[str] | None = None,
    ) -> dict[str, Any]:
        count = max(1, min(50, int(count)))
        evergreen_ratio = max(0, min(100, int(evergreen_ratio)))
        if mode not in ("llm_to_svg", "hybrid_blueprint"):
            mode = "hybrid_blueprint"

        cfg = {
            "count": count,
            "evergreen_ratio": evergreen_ratio,
            "mode": mode,
            "aspect_ratios": aspect_ratios or ["3:2", "16:9", "1:1"],
            "styles": styles or [],
        }
        job = self.db.create_job(
            mode=mode,
            total_requested=count,
            evergreen_ratio=evergreen_ratio,
            config=cfg,
        )
        job_id = job["id"]
        self._cancel_flags[job_id] = False
        self._job_logs[job_id] = []

        task = asyncio.create_task(self._run_job(job_id, cfg))
        self._active_tasks[job_id] = task
        return job

    def cancel_job(self, job_id: str) -> bool:
        self._cancel_flags[job_id] = True
        return job_id in self._active_tasks

    async def regenerate_single_asset(self, old_asset_id: str) -> dict[str, Any]:
        """Reject & blacklist old asset, then immediately forge a fresh replacement concept."""
        old = self.db.get_asset(old_asset_id)
        if not old:
            raise ValueError(f"Asset '{old_asset_id}' not found.")

        self.db.reject_and_blacklist_asset(old_asset_id, delete_files=True)

        # Build matching slot for same theme_type
        settings = get_settings()
        slots = self.calendar.plan_batch_slots(
            total_count=1,
            evergreen_ratio=100 if old["theme_type"] == "evergreen" else 0,
            min_days=settings["seasonal_lead_min_days"],
            max_days=settings["seasonal_lead_max_days"],
        )
        slot = slots[0]
        provider = get_active_provider()
        mode = old["mode"] if (old["mode"] == "hybrid_blueprint" or provider is not None) else "hybrid_blueprint"

        asset, _, _ = await self._produce_one_valid_asset(
            job_id=old.get("job_id"),
            slot=slot,
            mode=mode,
            allowed_styles=None,
            allowed_ratios=[old["aspect_ratio"]],
            provider=provider,
            blueprint_cache={},
            session_used_hashes=set(),
            phash_threshold=settings["phash_threshold"],
            max_concept_retries=6,
        )
        return asset

    async def _produce_one_valid_asset(
        self,
        job_id: str | None,
        slot: dict[str, Any],
        mode: str,
        allowed_styles: list[str] | None,
        allowed_ratios: list[str] | None,
        provider: Any,
        blueprint_cache: dict[str, dict[str, Any]],
        session_used_hashes: set[str],
        phash_threshold: int,
        max_concept_retries: int = 5,
    ) -> tuple[dict[str, Any], int, int]:
        """
        Attempt to generate, sanitize, validate metadata, and 3-layer-deduplicate 1 valid asset.
        Returns (saved_asset_dict, dup_rejections, invalid_rejections).
        """
        dup_rejects = 0
        invalid_rejects = 0

        for attempt in range(1, max_concept_retries + 1):
            concept: ConceptSpec = self.matrix.sample_unique_concept(
                slot=slot,
                allowed_styles=allowed_styles,
                allowed_ratios=allowed_ratios,
                session_used_hashes=session_used_hashes,
            )
            session_used_hashes.add(concept.concept_hash)

            # Generate raw SVG + metadata via Mode A or Mode B
            if mode == "llm_to_svg":
                if provider is None:
                    raise RuntimeError(
                        "Mode A (LLM-to-SVG) membutuhkan Gemini API Key gratis (atau provider OpenAI-compatible) "
                        "di tab Pengaturan. Untuk produksi lokal hemat kuota, gunakan Mode B (Hybrid Blueprint)."
                    )
                if job_id:
                    self._emit(
                        job_id,
                        "log",
                        {
                            "level": "info",
                            "message": f"[Mode A] Calling {provider.name} for '{concept.subject[:50]}...' ({concept.style_label})",
                        },
                    )
                prompt = build_svg_generation_prompt(concept)
                payload = await provider.generate_json(prompt)
            else:
                # Mode B: Hybrid AI Blueprint (1 API call per category) + Local Procedural Composer
                bp = blueprint_cache.get(concept.category_key)
                if bp is None and provider is not None:
                    try:
                        if job_id:
                            self._emit(
                                job_id,
                                "log",
                                {
                                    "level": "info",
                                    "message": f"[Mode B] Fetching 1 reusable AI Blueprint for '{concept.category_label}' (saves API quota)...",
                                },
                            )
                        bp_prompt = build_blueprint_prompt(concept)
                        bp = await provider.generate_json(bp_prompt)
                        blueprint_cache[concept.category_key] = bp
                    except Exception as exc:
                        if job_id:
                            self._emit(
                                job_id,
                                "log",
                                {
                                    "level": "warn",
                                    "message": f"[Mode B] AI Blueprint unavailable ({exc}); continuing with local procedural synthesis.",
                                },
                            )
                        bp = {}
                        blueprint_cache[concept.category_key] = bp

                payload = compose_svg_from_blueprint(concept, bp if bp else None)

            raw_svg = str(payload.get("svg") or "")
            raw_title = str(payload.get("title") or "")
            raw_keywords = payload.get("keywords") or []
            raw_cat = int(payload.get("category_id") or concept.adobe_category_id)

            # Strict SVG Sanitization & Optimization
            san = sanitize_and_validate_svg(
                raw_svg=raw_svg,
                expected_width=concept.svg_width,
                expected_height=concept.svg_height,
            )
            if not san.valid:
                invalid_rejects += 1
                if job_id:
                    self._emit(
                        job_id,
                        "log",
                        {
                            "level": "warn",
                            "message": f"Sanitizer rejected attempt {attempt}: {'; '.join(san.errors[:2])}",
                        },
                    )
                continue

            # Metadata Normalization & IP Compliance Validation
            meta = normalize_and_validate_metadata(
                title=raw_title,
                keywords=raw_keywords,
                category_id=raw_cat,
                ip_guard=self.ip_guard,
                core_keywords=concept.core_keywords,
                fallback_keywords=concept.secondary_keywords,
                strict=False,
            )
            if not meta.valid:
                invalid_rejects += 1
                if job_id:
                    self._emit(
                        job_id,
                        "log",
                        {
                            "level": "warn",
                            "message": f"Metadata rejected attempt {attempt}: {'; '.join(meta.errors[:2])}",
                        },
                    )
                continue

            # Write candidate files & run Layer 3 Visual Perceptual Hash Deduplication
            asset_id = uuid.uuid4().hex[:12]
            svg_path = self.staging_dir / f"{asset_id}.svg"
            png_path = self.staging_dir / f"{asset_id}_preview.png"
            svg_path.write_text(san.optimized_svg, encoding="utf-8")

            try:
                await asyncio.to_thread(render_svg_to_png, svg_path, png_path, 512)
                phash, dhash = await asyncio.to_thread(compute_image_hashes, png_path)
            except Exception as exc:
                invalid_rejects += 1
                svg_path.unlink(missing_ok=True)
                png_path.unlink(missing_ok=True)
                if job_id:
                    self._emit(job_id, "log", {"level": "warn", "message": f"Preview render failed: {exc}"})
                continue

            existing_hashes = self.db.get_all_visual_hashes()
            vcheck = check_visual_uniqueness(phash, dhash, existing_hashes, threshold=phash_threshold)

            if vcheck.is_duplicate:
                dup_rejects += 1
                svg_path.unlink(missing_ok=True)
                png_path.unlink(missing_ok=True)
                if job_id:
                    self._emit(
                        job_id,
                        "log",
                        {
                            "level": "warn",
                            "message": (
                                f"Layer 3 Visual Dedup REJECTED duplicate "
                                f"(Hamming={vcheck.min_distance} <= {phash_threshold}, matched {vcheck.matched_source}). "
                                f"Switching to fresh concept..."
                            ),
                        },
                    )
                continue

            # Save passing asset into SQLite Ledger
            saved = self.db.insert_asset(
                {
                    "id": asset_id,
                    "job_id": job_id,
                    "concept_hash": concept.concept_hash,
                    "concept_key": concept.concept_key,
                    "mode": mode,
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
                    "min_hamming_distance": vcheck.min_distance,
                    "title": meta.title,
                    "keywords": meta.keywords,
                    "adobe_category_id": meta.category_id,
                    "status": "pending",
                    "path_count": san.shape_count,
                    "file_size_bytes": san.file_size_bytes,
                    "validation": san.to_validation_dict(),
                }
            )
            return saved, dup_rejects, invalid_rejects

        raise RuntimeError(
            f"Could not produce a unique valid asset after {max_concept_retries} retries "
            f"(duplicates={dup_rejects}, invalid={invalid_rejects})."
        )

    async def _run_job(self, job_id: str, cfg: dict[str, Any]) -> None:
        settings = get_settings()
        count = int(cfg["count"])
        evergreen_ratio = int(cfg["evergreen_ratio"])
        mode = str(cfg["mode"])
        allowed_ratios = cfg.get("aspect_ratios") or ["3:2", "16:9", "1:1"]
        allowed_styles = cfg.get("styles") or None
        phash_threshold = settings["phash_threshold"]

        provider = get_active_provider()
        if mode == "llm_to_svg" and provider is None:
            err_msg = (
                "Mode A (LLM-to-SVG) memerlukan Gemini API Key di tab Pengaturan. "
                "Masukkan API Key gratis Google AI Studio atau pilih Mode B (Hybrid Blueprint)."
            )
            self._emit(job_id, "log", {"level": "error", "message": err_msg})
            job = self.db.update_job(
                job_id,
                status="failed",
                error_message=err_msg,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            self._emit(job_id, "done", {"job": job})
            self._active_tasks.pop(job_id, None)
            return

        slots = self.calendar.plan_batch_slots(
            total_count=count,
            evergreen_ratio=evergreen_ratio,
            min_days=settings["seasonal_lead_min_days"],
            max_days=settings["seasonal_lead_max_days"],
        )

        self._emit(
            job_id,
            "log",
            {
                "level": "info",
                "message": (
                    f"Batch started: {count} assets | Mode={mode} | "
                    f"Evergreen={evergreen_ratio}% / Seasonal={100-evergreen_ratio}% | "
                    f"pHash threshold={phash_threshold}"
                ),
            },
        )

        accepted = 0
        dup_total = 0
        invalid_total = 0
        blueprint_cache: dict[str, dict[str, Any]] = {}
        session_used_hashes: set[str] = set()

        try:
            for idx, slot in enumerate(slots, start=1):
                if self._cancel_flags.get(job_id):
                    self._emit(job_id, "log", {"level": "warn", "message": "Batch cancelled by user."})
                    job = self.db.update_job(
                        job_id,
                        status="cancelled",
                        completed_count=idx - 1,
                        accepted_count=accepted,
                        rejected_duplicate_count=dup_total,
                        rejected_invalid_count=invalid_total,
                        finished_at=datetime.now(timezone.utc).isoformat(),
                    )
                    self._emit(job_id, "done", {"job": job})
                    return

                try:
                    asset, d_rej, i_rej = await self._produce_one_valid_asset(
                        job_id=job_id,
                        slot=slot,
                        mode=mode,
                        allowed_styles=allowed_styles,
                        allowed_ratios=allowed_ratios,
                        provider=provider,
                        blueprint_cache=blueprint_cache,
                        session_used_hashes=session_used_hashes,
                        phash_threshold=phash_threshold,
                    )
                    accepted += 1
                    dup_total += d_rej
                    invalid_total += i_rej
                    job = self.db.update_job(
                        job_id,
                        completed_count=idx,
                        accepted_count=accepted,
                        rejected_duplicate_count=dup_total,
                        rejected_invalid_count=invalid_total,
                    )
                    self._emit(
                        job_id,
                        "progress",
                        {
                            "job": job,
                            "asset_id": asset["id"],
                            "message": (
                                f"[{idx}/{count}] ACCEPTED: {asset['title'][:64]}... "
                                f"({asset['path_count']} paths, Hamming={asset['min_hamming_distance']})"
                            ),
                        },
                    )
                except Exception as exc:
                    invalid_total += 1
                    job = self.db.update_job(
                        job_id,
                        completed_count=idx,
                        accepted_count=accepted,
                        rejected_duplicate_count=dup_total,
                        rejected_invalid_count=invalid_total,
                    )
                    self._emit(
                        job_id,
                        "progress",
                        {
                            "job": job,
                            "level": "error",
                            "message": f"[{idx}/{count}] Slot failed: {exc}",
                        },
                    )

            final_job = self.db.update_job(
                job_id,
                status="completed",
                completed_count=count,
                accepted_count=accepted,
                rejected_duplicate_count=dup_total,
                rejected_invalid_count=invalid_total,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            self._emit(
                job_id,
                "log",
                {
                    "level": "success",
                    "message": (
                        f"Batch finished! Accepted={accepted}/{count}, "
                        f"Duplicates Blocked={dup_total}, Sanitizer/Invalid Rejected={invalid_total}."
                    ),
                },
            )
            self._emit(job_id, "done", {"job": final_job})
        except Exception as exc:
            err_job = self.db.update_job(
                job_id,
                status="failed",
                error_message=str(exc),
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            self._emit(job_id, "log", {"level": "error", "message": f"Fatal batch error: {exc}"})
            self._emit(job_id, "done", {"job": err_job})
        finally:
            self._active_tasks.pop(job_id, None)
