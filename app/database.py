"""SQLite3 permanent ledger & blacklist for 3-layer uniqueness and export history."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import DB_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LedgerDB:
    """Thread-safe SQLite ledger for assets, permanent blacklist, jobs, and export batches."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS generation_jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    total_requested INTEGER NOT NULL,
                    completed_count INTEGER NOT NULL DEFAULT 0,
                    accepted_count INTEGER NOT NULL DEFAULT 0,
                    rejected_duplicate_count INTEGER NOT NULL DEFAULT 0,
                    rejected_invalid_count INTEGER NOT NULL DEFAULT 0,
                    evergreen_ratio INTEGER NOT NULL DEFAULT 70,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    error_message TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    finished_at TEXT
                );

                CREATE TABLE IF NOT EXISTS export_batches (
                    id TEXT PRIMARY KEY,
                    batch_name TEXT NOT NULL UNIQUE,
                    export_format TEXT NOT NULL,
                    asset_count INTEGER NOT NULL,
                    output_dir TEXT NOT NULL,
                    zip_path TEXT,
                    csv_path TEXT NOT NULL,
                    compliance_note_path TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    job_id TEXT,
                    concept_hash TEXT NOT NULL,
                    concept_key TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    theme_type TEXT NOT NULL,
                    category_key TEXT NOT NULL,
                    season_event TEXT DEFAULT '',
                    subject TEXT NOT NULL,
                    composition TEXT NOT NULL,
                    style TEXT NOT NULL,
                    palette_name TEXT NOT NULL,
                    aspect_ratio TEXT NOT NULL,
                    svg_width INTEGER NOT NULL,
                    svg_height INTEGER NOT NULL,
                    svg_path TEXT NOT NULL,
                    preview_png_path TEXT NOT NULL,
                    phash TEXT NOT NULL,
                    dhash TEXT NOT NULL,
                    min_hamming_distance INTEGER NOT NULL DEFAULT 64,
                    title TEXT NOT NULL,
                    keywords_json TEXT NOT NULL,
                    adobe_category_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    path_count INTEGER NOT NULL DEFAULT 0,
                    file_size_bytes INTEGER NOT NULL DEFAULT 0,
                    validation_json TEXT NOT NULL DEFAULT '{}',
                    exported_batch_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES generation_jobs(id) ON DELETE SET NULL,
                    FOREIGN KEY (exported_batch_id) REFERENCES export_batches(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_assets_concept_hash ON assets(concept_hash);
                CREATE INDEX IF NOT EXISTS idx_assets_status ON assets(status);
                CREATE INDEX IF NOT EXISTS idx_assets_created_at ON assets(created_at DESC);

                CREATE TABLE IF NOT EXISTS permanent_blacklist (
                    id TEXT PRIMARY KEY,
                    concept_hash TEXT NOT NULL,
                    concept_key TEXT DEFAULT '',
                    phash TEXT DEFAULT '',
                    dhash TEXT DEFAULT '',
                    reason TEXT NOT NULL,
                    source_asset_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_blacklist_concept_hash ON permanent_blacklist(concept_hash);
                CREATE INDEX IF NOT EXISTS idx_blacklist_phash ON permanent_blacklist(phash);
                """
            )

    # ------------------------------------------------------------------
    # Uniqueness Checks (Layer 2 & Layer 3 backing store)
    # ------------------------------------------------------------------
    def is_concept_hash_used(self, concept_hash: str) -> tuple[bool, str]:
        """Return (True, reason) if concept_hash exists in assets or permanent_blacklist."""
        with self._connect() as conn:
            bl = conn.execute(
                "SELECT reason FROM permanent_blacklist WHERE concept_hash = ? LIMIT 1",
                (concept_hash,),
            ).fetchone()
            if bl:
                return True, f"permanent_blacklist:{bl['reason']}"

            existing = conn.execute(
                "SELECT status FROM assets WHERE concept_hash = ? LIMIT 1",
                (concept_hash,),
            ).fetchone()
            if existing:
                return True, f"existing_asset:{existing['status']}"

        return False, ""

    def get_all_visual_hashes(self) -> list[dict[str, str]]:
        """Fetch all (phash, dhash, source, ref_id) across assets AND permanent_blacklist."""
        records: list[dict[str, str]] = []
        with self._connect() as conn:
            for row in conn.execute(
                "SELECT id, phash, dhash, status FROM assets WHERE phash != '' AND dhash != ''"
            ).fetchall():
                records.append(
                    {
                        "ref_id": row["id"],
                        "phash": row["phash"],
                        "dhash": row["dhash"],
                        "source": f"asset:{row['status']}",
                    }
                )
            for row in conn.execute(
                "SELECT id, phash, dhash, reason FROM permanent_blacklist WHERE phash != '' AND dhash != ''"
            ).fetchall():
                records.append(
                    {
                        "ref_id": row["id"],
                        "phash": row["phash"],
                        "dhash": row["dhash"],
                        "source": f"blacklist:{row['reason']}",
                    }
                )
        return records

    def add_to_permanent_blacklist(
        self,
        concept_hash: str,
        reason: str,
        concept_key: str = "",
        phash: str = "",
        dhash: str = "",
        source_asset_id: str = "",
    ) -> str:
        entry_id = uuid.uuid4().hex[:16]
        with self._connect() as conn:
            # Avoid duplicate identical blacklist rows
            exists = conn.execute(
                "SELECT id FROM permanent_blacklist WHERE concept_hash = ? AND phash = ? AND dhash = ? LIMIT 1",
                (concept_hash, phash, dhash),
            ).fetchone()
            if exists:
                return exists["id"]

            conn.execute(
                """
                INSERT INTO permanent_blacklist
                    (id, concept_hash, concept_key, phash, dhash, reason, source_asset_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (entry_id, concept_hash, concept_key, phash, dhash, reason, source_asset_id, _utc_now()),
            )
        return entry_id

    def list_blacklist(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM permanent_blacklist ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Assets CRUD
    # ------------------------------------------------------------------
    def insert_asset(self, data: dict[str, Any]) -> dict[str, Any]:
        asset_id = data.get("id") or uuid.uuid4().hex[:12]
        now = _utc_now()
        keywords_json = (
            json.dumps(data["keywords"], ensure_ascii=False)
            if isinstance(data.get("keywords"), list)
            else str(data.get("keywords_json", "[]"))
        )
        validation_json = (
            json.dumps(data["validation"], ensure_ascii=False)
            if isinstance(data.get("validation"), dict)
            else str(data.get("validation_json", "{}"))
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO assets (
                    id, job_id, concept_hash, concept_key, mode, theme_type, category_key,
                    season_event, subject, composition, style, palette_name, aspect_ratio,
                    svg_width, svg_height, svg_path, preview_png_path, phash, dhash,
                    min_hamming_distance, title, keywords_json, adobe_category_id, status,
                    path_count, file_size_bytes, validation_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    data.get("job_id"),
                    data["concept_hash"],
                    data["concept_key"],
                    data["mode"],
                    data["theme_type"],
                    data["category_key"],
                    data.get("season_event", ""),
                    data["subject"],
                    data["composition"],
                    data["style"],
                    data["palette_name"],
                    data["aspect_ratio"],
                    int(data["svg_width"]),
                    int(data["svg_height"]),
                    str(data["svg_path"]),
                    str(data["preview_png_path"]),
                    data["phash"],
                    data["dhash"],
                    int(data.get("min_hamming_distance", 64)),
                    data["title"],
                    keywords_json,
                    int(data["adobe_category_id"]),
                    data.get("status", "pending"),
                    int(data.get("path_count", 0)),
                    int(data.get("file_size_bytes", 0)),
                    validation_json,
                    now,
                    now,
                ),
            )
        return self.get_asset(asset_id)  # type: ignore[return-value]

    def _hydrate_asset(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        try:
            d["keywords"] = json.loads(d.get("keywords_json") or "[]")
        except json.JSONDecodeError:
            d["keywords"] = []
        try:
            d["validation"] = json.loads(d.get("validation_json") or "{}")
        except json.JSONDecodeError:
            d["validation"] = {}
        return d

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
            return self._hydrate_asset(row)

    def list_assets(
        self,
        status: str | None = None,
        limit: int = 200,
        exclude_rejected: bool = False,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM assets WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            elif exclude_rejected:
                rows = conn.execute(
                    "SELECT * FROM assets WHERE status != 'rejected' ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM assets ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._hydrate_asset(r) for r in rows if r is not None]  # type: ignore[misc]

    def update_asset_metadata(
        self,
        asset_id: str,
        title: str | None = None,
        keywords: list[str] | None = None,
        adobe_category_id: int | None = None,
    ) -> dict[str, Any] | None:
        asset = self.get_asset(asset_id)
        if not asset:
            return None
        new_title = title if title is not None else asset["title"]
        new_kw = keywords if keywords is not None else asset["keywords"]
        new_cat = int(adobe_category_id) if adobe_category_id is not None else int(asset["adobe_category_id"])
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE assets
                SET title = ?, keywords_json = ?, adobe_category_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, json.dumps(new_kw, ensure_ascii=False), new_cat, _utc_now(), asset_id),
            )
        return self.get_asset(asset_id)

    def set_asset_status(self, asset_id: str, status: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE assets SET status = ?, updated_at = ? WHERE id = ?",
                (status, _utc_now(), asset_id),
            )
        return self.get_asset(asset_id)

    def reject_and_blacklist_asset(self, asset_id: str, delete_files: bool = True) -> dict[str, Any] | None:
        """Permanently reject asset, add hashes to permanent_blacklist, and clean up staging files."""
        asset = self.get_asset(asset_id)
        if not asset:
            return None

        self.add_to_permanent_blacklist(
            concept_hash=asset["concept_hash"],
            concept_key=asset["concept_key"],
            phash=asset["phash"],
            dhash=asset["dhash"],
            reason="user_rejected",
            source_asset_id=asset_id,
        )

        with self._connect() as conn:
            conn.execute(
                "UPDATE assets SET status = 'rejected', updated_at = ? WHERE id = ?",
                (_utc_now(), asset_id),
            )

        if delete_files:
            for key in ("svg_path", "preview_png_path"):
                p = Path(asset.get(key) or "")
                if p.exists() and p.is_file():
                    try:
                        p.unlink()
                    except OSError:
                        pass

        return self.get_asset(asset_id)

    # ------------------------------------------------------------------
    # Generation Jobs
    # ------------------------------------------------------------------
    def create_job(
        self,
        mode: str,
        total_requested: int,
        evergreen_ratio: int,
        config: dict[str, Any],
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO generation_jobs
                    (id, status, mode, total_requested, evergreen_ratio, config_json, created_at)
                VALUES (?, 'running', ?, ?, ?, ?, ?)
                """,
                (job_id, mode, total_requested, evergreen_ratio, json.dumps(config), now),
            )
        return self.get_job(job_id)  # type: ignore[return-value]

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "status",
            "completed_count",
            "accepted_count",
            "rejected_duplicate_count",
            "rejected_invalid_count",
            "error_message",
            "finished_at",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_job(job_id)
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [job_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE generation_jobs SET {set_clause} WHERE id = ?", params)
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM generation_jobs WHERE id = ?", (job_id,)).fetchone()
            return dict(row) if row else None

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM generation_jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Export Batches
    # ------------------------------------------------------------------
    def record_export_batch(
        self,
        batch_name: str,
        export_format: str,
        asset_ids: list[str],
        output_dir: str,
        csv_path: str,
        compliance_note_path: str,
        zip_path: str | None = None,
    ) -> dict[str, Any]:
        batch_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO export_batches
                    (id, batch_name, export_format, asset_count, output_dir, zip_path, csv_path, compliance_note_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch_id,
                    batch_name,
                    export_format,
                    len(asset_ids),
                    output_dir,
                    zip_path,
                    csv_path,
                    compliance_note_path,
                    now,
                ),
            )
            for aid in asset_ids:
                row = conn.execute(
                    "SELECT concept_hash, concept_key, phash, dhash FROM assets WHERE id = ?",
                    (aid,),
                ).fetchone()
                conn.execute(
                    "UPDATE assets SET status = 'exported', exported_batch_id = ?, updated_at = ? WHERE id = ?",
                    (batch_id, now, aid),
                )
                if row:
                    # Also lock exported asset hashes permanently so they can never be regenerated
                    conn.execute(
                        """
                        INSERT INTO permanent_blacklist
                            (id, concept_hash, concept_key, phash, dhash, reason, source_asset_id, created_at)
                        VALUES (?, ?, ?, ?, ?, 'exported_asset', ?, ?)
                        """,
                        (
                            uuid.uuid4().hex[:16],
                            row["concept_hash"],
                            row["concept_key"],
                            row["phash"],
                            row["dhash"],
                            aid,
                            now,
                        ),
                    )
        return self.get_export_batch(batch_id)  # type: ignore[return-value]

    def get_export_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM export_batches WHERE id = ?", (batch_id,)).fetchone()
            return dict(row) if row else None

    def list_export_batches(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM export_batches ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            counts = {"pending": 0, "approved": 0, "rejected": 0, "exported": 0}
            for row in conn.execute("SELECT status, COUNT(*) as cnt FROM assets GROUP BY status").fetchall():
                if row["status"] in counts:
                    counts[row["status"]] = int(row["cnt"])
            bl_count = conn.execute("SELECT COUNT(*) FROM permanent_blacklist").fetchone()[0]
            batch_count = conn.execute("SELECT COUNT(*) FROM export_batches").fetchone()[0]
            counts["blacklisted_hashes"] = int(bl_count)
            counts["export_batches"] = int(batch_count)
            return counts
