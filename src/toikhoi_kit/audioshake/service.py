"""AudioShake API operations: credentials, models, tasks and batch runs."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..infrastructure import secrets
from .errors import AudioShakeServiceError

INPUT_EXTENSIONS = ("wav", "mp3", "mp4", "m4a", "aac", "flac", "aiff", "aif", "pcm", "mov")
DEFAULT_OUTPUT_DIR = Path("audioshake-output")
DEFAULT_TASK_LIMIT = 20

_DURATION = re.compile(r"^(\d+)\s*([smhdw])$")
_UNIT_NAMES = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def is_url(value: str | Path) -> bool:
    """True for public http(s) URLs accepted as AudioShake sources."""
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def source_stem(source: str | Path) -> str:
    """Filesystem/URL stem used to name the per-source output folder."""
    if is_url(source):
        stem = Path(urlsplit(str(source)).path).stem
        return stem or "source"
    return Path(source).stem or "source"


def collect_files(path: Path, *, recursive: bool = False) -> list[Path]:
    """Supported media files for a file path or directory (case-insensitive suffix)."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        return []
    files: set[Path] = set()
    matcher = path.rglob if recursive else path.glob
    for ext in INPUT_EXTENSIONS:
        files.update(matcher(f"*.{ext}"))
        files.update(matcher(f"*.{ext.upper()}"))
    return sorted(files)


def collect_sources(inputs: Sequence[str | Path], *, recursive: bool = False) -> list[str | Path]:
    """Expand SOURCE arguments: URLs pass through, directories list media files."""
    sources: list[str | Path] = []
    for raw in inputs:
        value = str(raw)
        if is_url(value):
            sources.append(value)
            continue
        path = Path(value)
        if not path.exists():
            raise AudioShakeServiceError(f"source does not exist: {value}", kind="usage")
        found = collect_files(path, recursive=recursive)
        if not found:
            raise AudioShakeServiceError(
                f"no supported audio/video files in: {value}", kind="usage"
            )
        sources.extend(found)
    if not sources:
        raise AudioShakeServiceError("no sources given", kind="usage")
    return sources


def output_dirs(root: Path, sources: Sequence[str | Path]) -> list[Path]:
    """One output directory per source, with -2/-3 suffixes for duplicate stems."""
    taken: set[str] = set()
    dirs: list[Path] = []
    for source in sources:
        stem = source_stem(source)
        name, count = stem, 1
        while name.casefold() in taken:
            count += 1
            name = f"{stem}-{count}"
        taken.add(name.casefold())
        dirs.append(root / name)
    return dirs


def normalize_models(models: str | Sequence[str]) -> list[str]:
    """Expand comma lists/repeated flags, rejecting empty entries and duplicates."""
    values = [models] if isinstance(models, str) else list(models)
    names: list[str] = []
    for value in values:
        for raw in str(value).split(","):
            name = raw.strip()
            if not name:
                raise AudioShakeServiceError("empty model name", kind="usage")
            if name in names:
                raise AudioShakeServiceError(f"duplicate model: {name}", kind="usage")
            names.append(name)
    if not names:
        raise AudioShakeServiceError("at least one model is required", kind="usage")
    return names


def parse_since(value: str) -> datetime:
    """Parse a duration like 24h/7d/30m or an ISO date/time into a UTC cutoff."""
    text = value.strip()
    match = _DURATION.match(text.lower())
    if match:
        amount, unit = match.groups()
        try:
            return datetime.now(UTC) - timedelta(**{_UNIT_NAMES[unit]: int(amount)})
        except OverflowError as exc:
            raise AudioShakeServiceError(
                f"--since value is too far back: {value}", kind="usage"
            ) from exc
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AudioShakeServiceError(
            f"--since must be an ISO date/time or duration like 24h, 7d, 30m: {value}",
            kind="usage",
        ) from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _session_bearer() -> str | None:
    try:
        from audioshake import auth
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise AudioShakeServiceError(f"missing dependency: {exc}", kind="dependency") from exc
    try:
        tokens = auth.get_valid_token()
    except Exception as exc:
        raise AudioShakeServiceError(
            f"AudioShake sign-in session could not be used: {exc}. "
            "Run `tk audioshake auth login` or set AUDIOSHAKE_API_KEY.",
            kind="auth",
        ) from exc
    if tokens is None:
        return None
    token = getattr(tokens, "api_token", None)
    return str(token) if token else None


def resolve_credentials(explicit_api_key: str | None = None) -> tuple[str | None, str | None]:
    """Return (api_key, bearer_token); explicit/env/stored key beats login session."""
    api_key = explicit_api_key or secrets.audioshake_api_key()
    if api_key:
        return api_key, None
    return None, _session_bearer()


def create_client(*, api_key: str | None = None, retries: int | None = None) -> Any:
    """Build an official AudioShake client lazily, or fail with auth guidance."""
    key, bearer = resolve_credentials(api_key)
    if not key and not bearer:
        raise AudioShakeServiceError(
            "AudioShake credentials not configured. Set AUDIOSHAKE_API_KEY, run "
            "`tk audioshake auth set-key`, or run `tk audioshake auth login`.",
            kind="auth",
        )
    try:
        from audioshake import AudioShake
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise AudioShakeServiceError(f"missing dependency: {exc}", kind="dependency") from exc
    kwargs: dict[str, Any] = {}
    if retries is not None:
        kwargs["retries"] = retries
    return AudioShake(api_key=key, bearer_token=bearer, **kwargs)


def _kind_for(exc: Exception) -> str:
    name = type(exc).__name__
    if name in ("AuthenticationError", "AuthError"):
        return "auth"
    if name in ("APIConnectionError", "APITimeoutError", "ServerError"):
        return "network"
    if name == "ValidationError":
        return "usage"
    if name in (
        "AudioShakeError",
        "TaskFailedError",
        "TaskTimeoutError",
        "APIError",
        "RateLimitError",
        "NotFoundError",
        "UnexpectedResponseError",
    ):
        return "provider"
    return "unexpected"


def wrap_error(exc: Exception, action: str) -> AudioShakeServiceError:
    """Convert SDK exceptions to AudioShakeServiceError with kind and status."""
    if isinstance(exc, AudioShakeServiceError):
        return exc
    kind = _kind_for(exc)
    message = str(exc) or type(exc).__name__
    if kind == "auth":
        message = (
            f"{message}. Run `tk audioshake auth login`, `tk audioshake auth set-key`, "
            "or set AUDIOSHAKE_API_KEY."
        )
    status = getattr(exc, "status", None)
    if not isinstance(status, int):
        status = None
    return AudioShakeServiceError(
        f"AudioShake {action} failed: {message}", kind=kind, status=status
    )


def _model_dict(model: Any) -> dict[str, Any]:
    return {
        "id": str(getattr(model, "id", "")),
        "name": str(getattr(model, "name", "")),
        "category": str(getattr(model, "category", "")),
        "description": str(getattr(model, "description", "")),
        "credits_per_minute": getattr(model, "credits_per_minute", None),
        "output_formats": list(getattr(model, "output_formats", ()) or ()),
        "input_formats": list(getattr(model, "input_formats", ()) or ()),
        "supported_languages": list(getattr(model, "supported_languages", ()) or ()),
        "max_input_seconds": getattr(model, "max_input_seconds", None),
        "access": str(getattr(model, "access", "enabled")),
        "enabled": bool(getattr(model, "enabled", True)),
    }


def _target_dict(target: Any) -> dict[str, Any]:
    outputs = []
    for output in getattr(target, "outputs", ()) or ():
        outputs.append(
            {
                "name": str(getattr(output, "name", "")),
                "format": str(getattr(output, "format", "")),
                "link": str(getattr(output, "link", "")),
            }
        )
    return {
        "model": str(getattr(target, "model", "")),
        "status": str(getattr(target, "status", "")),
        "cost": float(getattr(target, "cost", 0.0) or 0.0),
        "duration": getattr(target, "duration", None),
        "error": getattr(target, "error", None),
        "outputs": outputs,
    }


def task_to_dict(task: Any) -> dict[str, Any]:
    """JSON-friendly task summary (targets, outputs, cost and status)."""
    targets = tuple(getattr(task, "targets", ()) or ())
    done = bool(getattr(task, "done", False))
    failed = tuple(getattr(task, "failed", ()) or ())
    status = "processing"
    if done:
        status = "failed" if failed else "completed"
    raw = getattr(task, "raw", {}) or {}
    asset_id = raw.get("assetId") if isinstance(raw, dict) else None
    created = getattr(task, "created_at", None)
    return {
        "id": str(getattr(task, "id", "")),
        "status": status,
        "cost": float(getattr(task, "cost", 0.0) or 0.0),
        "created_at": created.isoformat() if isinstance(created, datetime) else None,
        "asset_id": asset_id if isinstance(asset_id, str) else None,
        "targets": [_target_dict(target) for target in targets],
    }


def list_models(
    *, all_models: bool = False, client: Any | None = None, api_key: str | None = None
) -> list[dict[str, Any]]:
    """List models available to this account with cost, formats and limits."""
    owns = client is None
    if client is None:
        client = create_client(api_key=api_key)
    try:
        models = client.models.list(enabled_only=not all_models)
        return [_model_dict(model) for model in models]
    except Exception as exc:
        raise wrap_error(exc, "models request") from exc
    finally:
        if owns:
            client.close()


def list_tasks(
    *,
    limit: int = DEFAULT_TASK_LIMIT,
    since: str | None = None,
    client: Any | None = None,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """List this account's recent tasks, newest first."""
    if int(limit) < 1:
        raise AudioShakeServiceError("--limit must be >= 1", kind="usage")
    cutoff = parse_since(since) if since else None
    owns = client is None
    if client is None:
        client = create_client(api_key=api_key)
    try:
        tasks = client.tasks.list(limit=int(limit), since=cutoff)
        return [task_to_dict(task) for task in tasks]
    except Exception as exc:
        raise wrap_error(exc, "tasks request") from exc
    finally:
        if owns:
            client.close()


def _failed_error(failed: Iterable[Any]) -> str | None:
    parts = []
    for target in failed:
        model = getattr(target, "model", "") or "target"
        reason = getattr(target, "error", None) or "failed"
        parts.append(f"{model}: {reason}")
    return "; ".join(parts) if parts else None


def run_sources(
    inputs: Sequence[str | Path],
    models: str | Sequence[str],
    *,
    output_dir: Path | None = None,
    format: str | None = None,
    residual: bool = False,
    language: str | None = None,
    num_speakers: int | None = None,
    download: bool = True,
    timeout: float = 3600.0,
    poll_interval: float = 10.0,
    recursive: bool = False,
    api_key: str | None = None,
    client: Any | None = None,
    dry_run: bool = False,
    on_source: Callable[[dict[str, Any]], object] | None = None,
) -> dict[str, Any]:
    """Run one or more models on files, folders or URLs, one folder per source."""
    if timeout <= 0:
        raise AudioShakeServiceError("--timeout must be > 0", kind="usage")
    if poll_interval <= 0:
        raise AudioShakeServiceError("--poll-interval must be > 0", kind="usage")
    if num_speakers is not None and int(num_speakers) < 1:
        raise AudioShakeServiceError("--num-speakers must be >= 1", kind="usage")
    sources = collect_sources(inputs, recursive=recursive)
    model_list = normalize_models(models)
    root = Path(output_dir) if output_dir is not None else DEFAULT_OUTPUT_DIR
    dirs = output_dirs(root, sources)
    plan = [
        {"source": str(source), "output_dir": str(folder)}
        for source, folder in zip(sources, dirs, strict=True)
    ]
    if dry_run:
        return {
            "dry_run": True,
            "models": model_list,
            "output_dir": str(root),
            "format": format,
            "residual": residual,
            "language": language,
            "num_speakers": num_speakers,
            "download": download,
            "recursive": recursive,
            "sources": plan,
            "summary": {
                "total": len(plan),
                "completed": 0,
                "partial": 0,
                "failed": 0,
                "total_cost": 0.0,
                "files_written": 0,
            },
        }

    if download:
        for folder in dirs:
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise AudioShakeServiceError(
                    f"cannot create output directory {folder}: {exc}", kind="usage"
                ) from exc

    owns = client is None
    if client is None:
        client = create_client(api_key=api_key)
    entries: list[dict[str, Any]] = []
    try:
        for source, folder in zip(sources, dirs, strict=True):
            entry: dict[str, Any] = {
                "source": str(source),
                "output_dir": str(folder),
                "status": "failed",
                "task_id": None,
                "asset_id": None,
                "cost": None,
                "files": [],
                "failed_models": [],
                "error": None,
                "error_kind": None,
            }
            try:
                result = client.run(
                    source,
                    model_list,
                    output_dir=folder,
                    format=format,
                    residual=residual,
                    language=language,
                    num_speakers=num_speakers,
                    download=download,
                    poll_interval=poll_interval,
                    timeout=timeout,
                )
            except Exception as exc:  # noqa: BLE001
                wrapped = wrap_error(exc, "run")
                entry["error"] = wrapped.message
                entry["error_kind"] = wrapped.kind
                task = getattr(exc, "task", None)
                if task is not None:
                    entry["task_id"] = str(getattr(task, "id", "")) or None
                    entry["cost"] = float(getattr(task, "cost", 0.0) or 0.0)
                    raw = getattr(task, "raw", {}) or {}
                    asset_id = raw.get("assetId") if isinstance(raw, dict) else None
                    entry["asset_id"] = asset_id if isinstance(asset_id, str) else None
            else:
                task = getattr(result, "task", None)
                files = [str(path) for path in (getattr(result, "files", ()) or ())]
                asset = getattr(result, "asset", None)
                failed = tuple(getattr(result, "failed", ()) or ())
                task_data = task_to_dict(task) if task is not None else None
                entry["status"] = "partial" if failed else "completed"
                entry["task_id"] = task_data["id"] if task_data else None
                entry["asset_id"] = (
                    str(getattr(asset, "id", ""))
                    if asset is not None and getattr(asset, "id", None)
                    else (task_data.get("asset_id") if task_data else None)
                )
                entry["cost"] = task_data["cost"] if task_data else None
                entry["files"] = files
                entry["failed_models"] = [str(getattr(t, "model", "")) for t in failed]
                entry["error"] = _failed_error(failed)
                if failed:
                    entry["error_kind"] = "provider"
                entry["task"] = task_data
            entries.append(entry)
            if on_source is not None:
                on_source(entry)
    finally:
        if owns:
            client.close()

    completed = sum(1 for entry in entries if entry["status"] == "completed")
    partial = sum(1 for entry in entries if entry["status"] == "partial")
    failed_count = sum(1 for entry in entries if entry["status"] == "failed")
    total_cost = sum(float(entry["cost"] or 0.0) for entry in entries)
    files_written = sum(len(entry["files"]) for entry in entries)
    return {
        "dry_run": False,
        "models": model_list,
        "output_dir": str(root),
        "format": format,
        "residual": residual,
        "language": language,
        "num_speakers": num_speakers,
        "download": download,
        "recursive": recursive,
        "sources": entries,
        "summary": {
            "total": len(entries),
            "completed": completed,
            "partial": partial,
            "failed": failed_count,
            "total_cost": total_cost,
            "files_written": files_written,
        },
    }
