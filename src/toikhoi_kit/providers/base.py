"""Provider protocol, errors and JSON job persistence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from toikhoi_kit.core import GenerationJob, MusicRequest

_SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "password",
    }
)


class ProviderError(RuntimeError):
    """Provider failure with HTTP status, retryability and job id when known."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        job_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = retryable
        self.job_id = job_id
        self.details = details or {}


@runtime_checkable
class MusicProvider(Protocol):
    """Minimal interface every generation provider implements."""

    name: str

    def capabilities(self) -> dict[str, Any]: ...

    def generate(self, request: MusicRequest) -> GenerationJob: ...

    def get_status(self, job_id: str) -> GenerationJob: ...

    def wait(self, job_id: str, **kwargs: Any) -> GenerationJob: ...

    def download(
        self, job: GenerationJob | str, out_path: str | Path, fmt: str = "wav"
    ) -> Path: ...


def _strip_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_secrets(item)
            for key, item in value.items()
            if str(key).lower() not in _SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [_strip_secrets(item) for item in value]
    return value


class JobStore:
    """Persist ``GenerationJob`` records keyed by id (JSON, atomic writes).

    With ``path=None`` the store is in-memory only. API keys/tokens are stripped
    before anything is written to disk.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._jobs: dict[str, dict[str, Any]] = {}
        if self.path is not None:
            self.load()

    def load(self) -> dict[str, GenerationJob]:
        """Reload jobs from disk (when configured) and return them by id."""
        if self.path is None:
            return {key: self.get(key) for key in self._jobs}
        if not self.path.is_file():
            self._jobs = {}
            return {}
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        raw = payload.get("jobs", payload) if isinstance(payload, dict) else {}
        self._jobs = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        return {
            key: job
            for key in sorted(self._jobs)
            if (job := self.get(key)) is not None
        }

    def save(self) -> None:
        """Atomically write the current jobs to ``self.path``."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(
            json.dumps({"jobs": self._jobs}, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def put(self, job: GenerationJob) -> GenerationJob:
        """Store a job, stripping secrets from its serialized form."""
        data = _strip_secrets(job.model_dump(mode="json"))
        self._jobs[job.id] = data
        self.save()
        return job

    def get(self, job_id: str) -> GenerationJob | None:
        """Return the stored job or ``None``."""
        data = self._jobs.get(job_id)
        return GenerationJob.model_validate(data) if data is not None else None

    def list(self) -> list[GenerationJob]:
        """List all stored jobs ordered by id."""
        return [
            GenerationJob.model_validate(self._jobs[key]) for key in sorted(self._jobs)
        ]


__all__ = ["JobStore", "MusicProvider", "MusicRequest", "ProviderError"]
