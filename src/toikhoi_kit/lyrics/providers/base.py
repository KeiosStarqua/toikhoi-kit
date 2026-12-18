"""Provider interface for remote lyrics transcription/alignment."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import LyricsValidationError


@dataclass(frozen=True)
class ProviderTaskState:
    """Normalized remote task state."""

    id: str
    status: str  # pending | processing | completed | failed
    asset_id: str | None = None
    cost: float | None = None
    duration_ms: int | None = None
    error: str | None = None


class LyricsProvider(ABC):
    """Minimal lifecycle used by the lyrics service.

    Splitting upload/create/wait/download lets the service persist remote ids
    between steps and resume without submitting a second billed task.
    """

    name: str = ""

    @abstractmethod
    def upload(self, path: Path) -> str:
        """Upload an audio file and return its remote asset id."""

    @abstractmethod
    def create_task(self, asset_id: str, *, model: str, language: str | None) -> ProviderTaskState:
        """Create a remote transcription/alignment task."""

    @abstractmethod
    def get_task(self, task_id: str) -> ProviderTaskState:
        """Fetch the current state of a remote task."""

    @abstractmethod
    def wait_task(
        self,
        task_id: str,
        *,
        timeout: float,
        poll_interval: float,
        on_poll: Callable[[ProviderTaskState], object] | None = None,
    ) -> ProviderTaskState:
        """Poll a remote task until it completes, fails or times out."""

    @abstractmethod
    def download_raw(self, task_id: str, output_dir: Path) -> Path:
        """Download the raw JSON provider output and return its path."""

    def close(self) -> None:
        """Release client resources if any."""


def get_provider(name: str = "audioshake", **options: Any) -> LyricsProvider:
    """Build a provider by id; keeps heavy SDK imports out of package import."""
    if name == "audioshake":
        from .audioshake import AudioShakeProvider

        return AudioShakeProvider()
    if name == "local":
        from .local import LocalProvider

        return LocalProvider(**options)
    raise LyricsValidationError(f"unknown lyrics provider {name!r} (use audioshake or local)")
