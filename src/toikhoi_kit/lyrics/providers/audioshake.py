"""AudioShake provider adapter backed by the official ``audioshake`` SDK."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...infrastructure import secrets
from ..errors import LyricsProviderError
from .base import LyricsProvider, ProviderTaskState


def _resolve_credentials(explicit_api_key: str | None = None) -> tuple[str | None, str | None]:
    """Resolve API key first, else cached SDK login bearer token."""
    api_key = explicit_api_key or secrets.audioshake_api_key()
    if api_key:
        return api_key, None
    try:
        from audioshake import auth
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise LyricsProviderError(f"missing dependency: {exc}") from exc
    try:
        tokens = auth.get_valid_token()
    except Exception as exc:
        raise LyricsProviderError(
            f"AudioShake sign-in session could not be used: {exc}. "
            "Run `tk vocal lyrics auth login` or set AUDIOSHAKE_API_KEY.",
            retryable=False,
        ) from exc
    if tokens is not None:
        return None, tokens.api_token
    return None, None


class AudioShakeProvider(LyricsProvider):
    """Lazy wrapper around ``audioshake.AudioShake``.

    The SDK is imported only when a remote operation runs, so non-network
    commands and CLI help stay fast.
    """

    name = "audioshake"

    def __init__(self, api_key: str | None = None, client: Any | None = None) -> None:
        self._api_key = api_key
        self._client = client
        self._owns_client = client is None

    def _sdk(self) -> Any:
        if self._client is None:
            try:
                from audioshake import AudioShake
            except ImportError as exc:  # pragma: no cover - dependency is pinned
                raise LyricsProviderError(f"missing dependency: {exc}") from exc
            api_key, bearer_token = _resolve_credentials(self._api_key)
            self._client = AudioShake(api_key=api_key, bearer_token=bearer_token)
        return self._client

    def close(self) -> None:
        if self._client is not None and self._owns_client:
            self._client.close()
        self._client = None

    def upload(self, path: Path) -> str:
        try:
            asset = self._sdk().assets.upload(path)
        except Exception as exc:
            raise _wrap_error(exc) from exc
        return str(asset.id)

    def create_task(self, asset_id: str, *, model: str, language: str | None) -> ProviderTaskState:
        try:
            from audioshake import Target

            target = Target(
                model=model,
                formats=("json",),
                language=None if language in (None, "", "auto") else language,
            )
            task = self._sdk().tasks.create(asset_id, [target])
        except Exception as exc:
            raise _wrap_error(exc, submit=True) from exc
        return _state_from_task(task, fallback_asset_id=asset_id)

    def get_task(self, task_id: str) -> ProviderTaskState:
        try:
            task = self._sdk().tasks.get(task_id)
        except Exception as exc:
            raise _wrap_error(exc) from exc
        return _state_from_task(task)

    def wait_task(
        self,
        task_id: str,
        *,
        timeout: float,
        poll_interval: float,
        on_poll: Callable[[ProviderTaskState], object] | None = None,
    ) -> ProviderTaskState:
        def poll(task: Any) -> None:
            if on_poll is not None:
                on_poll(_state_from_task(task))

        try:
            task = self._sdk().tasks.wait(
                task_id,
                poll_interval=poll_interval,
                timeout=timeout,
                on_poll=poll,
            )
        except Exception as exc:
            task_error = _task_from_exception(exc)
            if task_error is not None:
                return _state_from_task(task_error)
            raise _wrap_error(exc) from exc
        return _state_from_task(task)

    def download_raw(self, task_id: str, output_dir: Path) -> Path:
        try:
            client = self._sdk()
            task = client.tasks.get(task_id)
            output_dir.mkdir(parents=True, exist_ok=True)
            paths = client.tasks.download(task, output_dir)
        except Exception as exc:
            raise _wrap_error(exc) from exc
        downloads = [Path(item) for item in paths]
        json_files = [p for p in downloads if p.suffix.lower() == ".json"]
        if not json_files:
            raise LyricsProviderError(
                f"AudioShake task {task_id} produced no JSON output", retryable=False
            )
        return min(json_files)


def _task_from_exception(exc: Exception) -> Any | None:
    name = type(exc).__name__
    if name == "TaskFailedError":
        return getattr(exc, "task", None)
    return None


def _state_from_task(task: Any, *, fallback_asset_id: str | None = None) -> ProviderTaskState:
    targets = tuple(getattr(task, "targets", ()) or ())
    failed = [target for target in targets if getattr(target, "status", "") == "failed"]
    done = bool(targets) and all(
        getattr(target, "status", "") in ("completed", "failed") for target in targets
    )
    if failed:
        status = "failed"
    elif done:
        status = "completed"
    elif any(getattr(target, "status", "") == "processing" for target in targets):
        status = "processing"
    else:
        status = "pending"

    raw = getattr(task, "raw", {}) or {}
    asset_id = raw.get("assetId") if isinstance(raw, dict) else None
    if not isinstance(asset_id, str) or not asset_id:
        asset_id = fallback_asset_id

    duration_ms: int | None = None
    for target in targets:
        duration = getattr(target, "duration", None)
        if isinstance(duration, (int, float)) and duration > 0:
            duration_ms = round(float(duration) * 1000)
            break

    error_text: str | None = None
    if failed:
        reasons = []
        for target in failed:
            model = getattr(target, "model", "") or "target"
            reason = getattr(target, "error", None) or "failed"
            reasons.append(f"{model}: {reason}")
        error_text = "; ".join(reasons)

    cost = getattr(task, "cost", None)
    return ProviderTaskState(
        id=str(getattr(task, "id", "")),
        status=status,
        asset_id=asset_id if isinstance(asset_id, str) else None,
        cost=float(cost) if isinstance(cost, (int, float)) else None,
        duration_ms=duration_ms,
        error=error_text,
    )


def _wrap_error(exc: Exception, *, submit: bool = False) -> LyricsProviderError:
    if isinstance(exc, LyricsProviderError):
        return exc
    message = str(exc) or type(exc).__name__
    status = getattr(exc, "status", None)
    if not isinstance(status, int):
        status = None
    name = type(exc).__name__
    if name in ("ValidationError",):
        return LyricsProviderError(message, retryable=False, status=status)
    if name in ("AuthenticationError", "AuthError"):
        return LyricsProviderError(
            f"AudioShake authentication failed: {message}. "
            "Set AUDIOSHAKE_API_KEY or run `tk vocal lyrics auth login`.",
            retryable=False,
            status=status,
        )
    if name in ("APIConnectionError", "APITimeoutError"):
        ambiguous = submit
        return LyricsProviderError(
            f"AudioShake connection failed: {message}",
            ambiguous=ambiguous,
            retryable=True,
            status=status,
        )
    if name in ("ServerError",):
        ambiguous = submit and status not in (429, 503)
        return LyricsProviderError(
            f"AudioShake server error: {message}",
            ambiguous=ambiguous,
            retryable=True,
            status=status,
        )
    if name in ("TaskTimeoutError",):
        return LyricsProviderError(
            f"AudioShake task timed out: {message}", retryable=True, status=status
        )
    if name in ("APIError", "RateLimitError", "NotFoundError"):
        ambiguous = submit and status not in (400, 401, 403, 404, 408, 409, 422, 425, 429, 503)
        return LyricsProviderError(
            f"AudioShake request failed: {message}",
            ambiguous=ambiguous,
            retryable=bool(status and status >= 500),
            status=status,
        )
    if name == "TaskFailedError":
        return LyricsProviderError(f"AudioShake task failed: {message}", status=status)
    return LyricsProviderError(message, ambiguous=submit, status=status)
