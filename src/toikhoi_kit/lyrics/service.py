"""Lyrics service: transcription orchestration, cache persistence and queries."""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..infrastructure.database import default_db_path, default_storage_dir
from .analysis import (
    build_context,
    compute_statistics,
    flat_words,
    line_summaries,
    lyrics_text,
    slice_artifact,
)
from .cache import build_cache_key, hash_audio
from .errors import LyricsNotFoundError, LyricsProviderError, LyricsValidationError
from .exporters import export_json, export_lrc, export_srt, export_txt
from .models import LyricsArtifact, LyricsJob
from .normalize import normalize_raw
from .providers import LyricsProvider, ProviderTaskState, get_provider
from .repository import LyricsRepository

SUPPORTED_MODELS = ("alignment", "transcription")
DEFAULT_MODELS = {"audioshake": "alignment", "local": "acestep-transcriber"}
PROVIDER_MODELS = {"audioshake": SUPPORTED_MODELS}


def _resolve_model(provider_id: str, model: str | None) -> str:
    resolved = (model or "").strip() or DEFAULT_MODELS.get(provider_id, "")
    if not resolved:
        raise LyricsValidationError(f"model is required for lyrics provider {provider_id!r}")
    allowed = PROVIDER_MODELS.get(provider_id)
    if allowed is not None and resolved not in allowed:
        raise LyricsValidationError(
            f"unsupported lyrics model {resolved!r} for provider {provider_id!r} "
            f"(use {' or '.join(allowed)})"
        )
    return resolved


def transcribe_audio(
    audio_path: str | Path,
    *,
    provider_name: str = "audioshake",
    model: str | None = None,
    language: str = "auto",
    wait: bool = True,
    force: bool = False,
    output_dir: str | Path | None = None,
    timeout: float = 600.0,
    poll_interval: float = 5.0,
    device: str | None = None,
    compute_type: str | None = None,
    db_path: str | Path | None = None,
    provider: LyricsProvider | None = None,
) -> dict[str, Any]:
    """Transcribe/align audio once and cache the normalized lyrics artifact."""
    audio = Path(audio_path)
    if not audio.is_file():
        raise LyricsNotFoundError(f"audio file not found: {audio}")
    if timeout <= 0:
        raise LyricsValidationError("--timeout must be positive")
    if poll_interval <= 0:
        raise LyricsValidationError("--poll-interval must be positive")
    language = (language or "auto").strip().lower() or "auto"
    audio_hash = hash_audio(audio)
    if provider is None:
        options = {
            key: value
            for key, value in (("device", device), ("compute_type", compute_type))
            if value is not None
        }
        prov = get_provider(provider_name, **options) if options else get_provider(provider_name)
    else:
        prov = provider
    provider_id = prov.name or provider_name
    model = _resolve_model(provider_id, model)
    repo = LyricsRepository(Path(db_path) if db_path is not None else default_db_path())
    started_existing = False
    try:
        job, fresh = repo.acquire_job(
            audio_hash, str(audio), provider_id, model, language, force=force
        )
        started_existing = not fresh
        if job.status == "completed" and job.result_path and not force:
            artifact_path = Path(job.result_path) / "lyrics.json"
            if artifact_path.is_file():
                artifact = LyricsArtifact.from_dict(
                    json.loads(artifact_path.read_text(encoding="utf-8"))
                )
                return _completed_payload(job, artifact, cached=True)

        state: ProviderTaskState | None = None
        if fresh or job.status == "uploading":
            if not job.remote_asset_id:
                try:
                    asset_id = prov.upload(audio)
                except Exception as exc:
                    repo.update_job(job.id, status="failed", error_message=str(exc))
                    raise
                job = repo.update_job(
                    job.id, remote_asset_id=asset_id, status="submitting", error_message=None
                )
            try:
                state = prov.create_task(
                    str(job.remote_asset_id),
                    model=model,
                    language=None if language == "auto" else language,
                )
            except LyricsProviderError as exc:
                status = "submission_unknown" if exc.ambiguous else "failed"
                job = repo.update_job(job.id, status=status, error_message=str(exc))
                if exc.ambiguous:
                    raise LyricsProviderError(
                        f"{exc}; task submission outcome is unknown, so it will not be retried "
                        "automatically. Check the AudioShake dashboard or pass --force to submit "
                        "a new task.",
                        ambiguous=True,
                        retryable=exc.retryable,
                        status=exc.status,
                    ) from exc
                raise
            except Exception as exc:
                message = str(exc) or type(exc).__name__
                repo.update_job(job.id, status="submission_unknown", error_message=message)
                raise LyricsProviderError(
                    f"{message}; task submission outcome is unknown and will not be retried "
                    "automatically (pass --force to submit again).",
                    ambiguous=True,
                ) from exc
            if not state.id:
                repo.update_job(
                    job.id, status="failed", error_message="provider returned no task id"
                )
                raise LyricsProviderError("AudioShake returned no task id")
            job = repo.update_job(
                job.id,
                remote_task_id=state.id,
                status="submitted",
                cost_credits=state.cost,
                duration_ms=state.duration_ms,
                error_message=None,
            )
        elif job.status == "submitting":
            message = (
                "previous task submission was interrupted and its outcome is unknown; "
                "not retrying automatically. Check the AudioShake dashboard or pass --force."
            )
            repo.update_job(job.id, status="submission_unknown", error_message=message)
            raise LyricsProviderError(message, ambiguous=True)
        elif job.status == "submission_unknown":
            raise LyricsProviderError(
                "previous task submission outcome is unknown; not retrying automatically. "
                "Check the AudioShake dashboard or pass --force to submit a new task.",
                ambiguous=True,
            )

        if not job.remote_task_id:
            raise LyricsProviderError("lyrics job has no remote task id")
        task_id = job.remote_task_id

        if state is None:
            if not wait:
                state = prov.get_task(task_id)
            else:
                state = prov.wait_task(
                    task_id,
                    timeout=float(timeout),
                    poll_interval=float(poll_interval),
                    on_poll=lambda polled: repo.update_job(
                        job.id,
                        status="processing",
                        cost_credits=polled.cost,
                        duration_ms=polled.duration_ms,
                    ),
                )
        elif wait:
            state = prov.wait_task(
                task_id,
                timeout=float(timeout),
                poll_interval=float(poll_interval),
                on_poll=lambda polled: repo.update_job(
                    job.id,
                    status="processing",
                    cost_credits=polled.cost,
                    duration_ms=polled.duration_ms,
                ),
            )

        if state.status == "failed":
            error = state.error or "AudioShake task failed"
            job = repo.update_job(
                job.id,
                status="failed",
                cost_credits=state.cost,
                duration_ms=state.duration_ms or job.duration_ms,
                error_message=error,
            )
            raise LyricsProviderError(
                error, status=state.status if isinstance(state.status, int) else None
            )

        if state.status != "completed":
            if not wait:
                next_status = "processing" if state.status == "processing" else "submitted"
                job = repo.update_job(
                    job.id,
                    status=next_status,
                    cost_credits=state.cost,
                    duration_ms=state.duration_ms or job.duration_ms,
                )
                return {
                    "status": next_status,
                    "artifact_id": job.id,
                    "task_id": task_id,
                    "language": language,
                    "duration_ms": job.duration_ms,
                    "word_count": None,
                    "line_count": None,
                    "cached": False,
                    "provider": provider_id,
                    "model": model,
                    "cost_credits": job.cost_credits,
                    "result_dir": None,
                }
            raise LyricsProviderError(
                f"AudioShake task ended in unexpected status {state.status!r}"
            )

        artifact, _result_dir = _download_and_persist(
            repo,
            job,
            prov,
            task_id=task_id,
            state=state,
            model=model,
            language=language,
            output_dir=output_dir,
            audio=audio,
            audio_hash=audio_hash,
        )
        job = repo.get_job(job.id) or job
        return _completed_payload(job, artifact, cached=False, resumed=started_existing)
    finally:
        repo.close()
        if provider is None:
            prov.close()


def _download_and_persist(
    repo: LyricsRepository,
    job: LyricsJob,
    provider: LyricsProvider,
    *,
    task_id: str,
    state: ProviderTaskState,
    model: str,
    language: str,
    output_dir: str | Path | None,
    audio: Path,
    audio_hash: str,
) -> tuple[LyricsArtifact, Path]:
    if output_dir is not None:
        result_dir = Path(output_dir).expanduser()
    else:
        result_dir = default_storage_dir() / job.id
    result_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=".provider-", dir=result_dir) as tmp:
            raw_path = provider.download_raw(task_id, Path(tmp))
            raw_bytes = raw_path.read_bytes()
        raw_json_path = result_dir / "provider.raw.json"
        raw_json_path.write_bytes(raw_bytes)
        raw = json.loads(raw_bytes.decode("utf-8"))
        artifact = normalize_raw(
            raw,
            provider=job.provider,
            model=model,
            language=language,
        )
        duration_ms = state.duration_ms or artifact.duration_ms
        artifact = replace(artifact, duration_ms=duration_ms)
        (result_dir / "lyrics.json").write_text(export_json(artifact), encoding="utf-8")
        (result_dir / "lyrics.txt").write_text(export_txt(artifact), encoding="utf-8")
        (result_dir / "lyrics.lrc").write_text(export_lrc(artifact), encoding="utf-8")
        (result_dir / "lyrics.srt").write_text(export_srt(artifact), encoding="utf-8")
        manifest = {
            "schema_version": 1,
            "artifact_id": job.id,
            "provider": job.provider,
            "model": model,
            "language": language,
            "status": "completed",
            "duration_ms": duration_ms,
            "cost_credits": state.cost if state.cost is not None else job.cost_credits,
            "audio_path": str(audio),
            "audio_hash": audio_hash,
            "cache_key": build_cache_key(audio_hash, job.provider, model, language),
            "remote_asset_id": job.remote_asset_id or state.asset_id,
            "remote_task_id": task_id,
            "files": [
                "manifest.json",
                "provider.raw.json",
                "lyrics.json",
                "lyrics.txt",
                "lyrics.lrc",
                "lyrics.srt",
            ],
            "created_at": job.created_at,
            "updated_at": int(time.time()),
        }
        (result_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except Exception as exc:
        message = str(exc) or type(exc).__name__
        repo.update_job(
            job.id,
            status="failed",
            cost_credits=state.cost,
            duration_ms=state.duration_ms or job.duration_ms,
            error_message=message,
        )
        if isinstance(exc, LyricsProviderError):
            raise
        raise LyricsProviderError(f"failed to persist lyrics artifact: {message}") from exc

    repo.update_job(
        job.id,
        status="completed",
        cost_credits=state.cost if state.cost is not None else job.cost_credits,
        duration_ms=duration_ms,
        result_path=str(result_dir),
        error_message=None,
    )
    return artifact, result_dir


def _completed_payload(
    job: LyricsJob,
    artifact: LyricsArtifact,
    *,
    cached: bool,
    resumed: bool = False,
) -> dict[str, Any]:
    stats = compute_statistics(artifact)
    result_dir = job.result_path
    artifacts: list[str] = []
    if result_dir:
        for name in ("lyrics.json", "lyrics.txt", "lyrics.lrc", "lyrics.srt", "provider.raw.json"):
            path = Path(result_dir) / name
            if path.is_file():
                artifacts.append(str(path))
    return {
        "status": "completed",
        "artifact_id": job.id,
        "language": artifact.language,
        "duration_ms": artifact.duration_ms,
        "word_count": stats["word_count"],
        "line_count": stats["line_count"],
        "cached": cached,
        "resumed": resumed,
        "provider": artifact.provider,
        "model": artifact.model,
        "cost_credits": job.cost_credits,
        "task_id": job.remote_task_id,
        "result_dir": result_dir,
        "artifacts": artifacts,
    }


def load_artifact(
    audio_path: str | Path,
    *,
    db_path: str | Path | None = None,
) -> tuple[LyricsJob, LyricsArtifact]:
    """Load the latest completed cached artifact for an audio file (no API call)."""
    audio = Path(audio_path)
    if not audio.is_file():
        raise LyricsNotFoundError(f"audio file not found: {audio}")
    audio_hash = hash_audio(audio)
    repo = LyricsRepository(Path(db_path) if db_path is not None else default_db_path())
    try:
        candidates = repo.completed_for_hash(audio_hash)
        for job in candidates:
            if not job.result_path:
                continue
            artifact_path = Path(job.result_path) / "lyrics.json"
            if not artifact_path.is_file():
                continue
            artifact = LyricsArtifact.from_dict(
                json.loads(artifact_path.read_text(encoding="utf-8"))
            )
            return job, artifact
    finally:
        repo.close()
    raise LyricsNotFoundError(
        f"no cached lyrics for {audio}; run `tk vocal lyrics transcribe {audio}` first"
    )


def show_lyrics(
    audio_path: str | Path,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    job, artifact = load_artifact(audio_path, db_path=db_path)
    sliced = slice_artifact(artifact, start_ms=start_ms, end_ms=end_ms)
    return {
        "artifact_id": job.id,
        "language": artifact.language,
        "duration_ms": artifact.duration_ms,
        "text": lyrics_text(sliced),
        "lines": line_summaries(sliced),
    }


def words_for_audio(
    audio_path: str | Path,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    _job, artifact = load_artifact(audio_path, db_path=db_path)
    sliced = slice_artifact(artifact, start_ms=start_ms, end_ms=end_ms)
    return {"words": flat_words(sliced)}


def lines_for_audio(
    audio_path: str | Path,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    _job, artifact = load_artifact(audio_path, db_path=db_path)
    sliced = slice_artifact(artifact, start_ms=start_ms, end_ms=end_ms)
    return {"lines": line_summaries(sliced)}


def context_for_audio(
    audio_path: str | Path,
    *,
    bpm: float | None = None,
    profile: str = "full",
    include: str | None = None,
    pause_threshold_ms: int = 300,
    min_gap_ms: int = 0,
    max_gap_ms: int | None = None,
    start_ms: int | None = None,
    end_ms: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    _job, artifact = load_artifact(audio_path, db_path=db_path)
    sliced = slice_artifact(artifact, start_ms=start_ms, end_ms=end_ms)
    return build_context(
        sliced,
        bpm=bpm,
        profile=profile,
        include=include,
        pause_threshold_ms=pause_threshold_ms,
        min_gap_ms=min_gap_ms,
        max_gap_ms=max_gap_ms,
    )


__all__ = [
    "DEFAULT_MODELS",
    "PROVIDER_MODELS",
    "SUPPORTED_MODELS",
    "context_for_audio",
    "lines_for_audio",
    "load_artifact",
    "show_lyrics",
    "transcribe_audio",
    "words_for_audio",
]
