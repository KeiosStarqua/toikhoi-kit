"""SQLite persistence for lyrics jobs."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Self

from ..infrastructure.database import connect, default_db_path
from .models import LyricsJob

ACTIVE_STATUSES = ("uploading", "submitting", "submitted", "processing")
REUSABLE_STATUSES = (*ACTIVE_STATUSES, "completed", "submission_unknown")
_UPDATE_COLUMNS = {
    "remote_asset_id",
    "remote_task_id",
    "status",
    "duration_ms",
    "cost_credits",
    "result_path",
    "error_message",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lyrics_jobs (
    id TEXT PRIMARY KEY,
    audio_hash TEXT NOT NULL,
    audio_path TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'auto',
    remote_asset_id TEXT,
    remote_task_id TEXT,
    status TEXT NOT NULL,
    duration_ms INTEGER,
    cost_credits REAL,
    result_path TEXT,
    error_message TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lyrics_cache
ON lyrics_jobs (audio_hash, provider, model, language);
CREATE UNIQUE INDEX IF NOT EXISTS idx_remote_task
ON lyrics_jobs (provider, remote_task_id)
WHERE remote_task_id IS NOT NULL;
"""


class LyricsRepository:
    """Job repository with transaction-protected cache reservation."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.conn = connect(self.db_path)
        self.conn.executescript(_SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def acquire_job(
        self,
        audio_hash: str,
        audio_path: str,
        provider: str,
        model: str,
        language: str,
        *,
        force: bool = False,
    ) -> tuple[LyricsJob, bool]:
        """Return an existing reusable job or reserve a new ``uploading`` job.

        The lookup and insert run in one ``BEGIN IMMEDIATE`` transaction, so two
        processes cannot both reserve the same audio/provider/model/language.
        Active remote jobs are always reused even with ``force``.
        """
        now = int(time.time())
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                """
                SELECT * FROM lyrics_jobs
                WHERE audio_hash = ? AND provider = ? AND model = ? AND language = ?
                  AND status IN (?, ?, ?, ?, ?, ?)
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (audio_hash, provider, model, language, *REUSABLE_STATUSES),
            ).fetchone()
            if row is not None:
                job = LyricsJob.from_row(row)
                reusable = not force or job.status in ACTIVE_STATUSES
                if reusable:
                    self.conn.execute("COMMIT")
                    return job, False
            job_id = f"lyrics_{uuid.uuid4().hex[:12]}"
            self.conn.execute(
                """
                INSERT INTO lyrics_jobs (
                    id, audio_hash, audio_path, provider, model, language,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'uploading', ?, ?)
                """,
                (job_id, audio_hash, audio_path, provider, model, language, now, now),
            )
            row = self.conn.execute("SELECT * FROM lyrics_jobs WHERE id = ?", (job_id,)).fetchone()
            job = LyricsJob.from_row(row)
            self.conn.execute("COMMIT")
            return job, True
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def get_job(self, job_id: str) -> LyricsJob | None:
        row = self.conn.execute("SELECT * FROM lyrics_jobs WHERE id = ?", (job_id,)).fetchone()
        return LyricsJob.from_row(row) if row is not None else None

    def update_job(self, job_id: str, **fields: Any) -> LyricsJob:
        unknown = set(fields) - _UPDATE_COLUMNS
        if unknown:
            raise ValueError(f"unknown lyrics job fields: {sorted(unknown)}")
        if not fields:
            job = self.get_job(job_id)
            if job is None:
                raise KeyError(job_id)
            return job
        fields["updated_at"] = int(time.time())
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [fields[name] for name in fields]
        self.conn.execute(f"UPDATE lyrics_jobs SET {assignments} WHERE id = ?", (*values, job_id))
        job = self.get_job(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def completed_for_hash(self, audio_hash: str) -> list[LyricsJob]:
        rows = self.conn.execute(
            """
            SELECT * FROM lyrics_jobs
            WHERE audio_hash = ? AND status = 'completed'
            ORDER BY updated_at DESC, created_at DESC, rowid DESC
            """,
            (audio_hash,),
        ).fetchall()
        return [LyricsJob.from_row(row) for row in rows]

    def find_by_remote_task(self, provider: str, remote_task_id: str) -> LyricsJob | None:
        row = self.conn.execute(
            "SELECT * FROM lyrics_jobs WHERE provider = ? AND remote_task_id = ?",
            (provider, remote_task_id),
        ).fetchone()
        return LyricsJob.from_row(row) if row is not None else None

    def list_jobs(self, limit: int = 20) -> list[LyricsJob]:
        rows = self.conn.execute(
            "SELECT * FROM lyrics_jobs ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [LyricsJob.from_row(row) for row in rows]


def dump_job(job: LyricsJob) -> str:
    return json.dumps(job.to_dict(), indent=2, ensure_ascii=False)


__all__ = [
    "ACTIVE_STATUSES",
    "REUSABLE_STATUSES",
    "LyricsRepository",
    "dump_job",
]
