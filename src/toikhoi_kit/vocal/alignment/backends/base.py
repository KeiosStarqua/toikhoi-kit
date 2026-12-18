"""Time-stretch backend protocol and shared errors."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from ..warp import WarpPoint


class BackendUnavailableError(RuntimeError):
    """Raised when an optional external time-stretch backend cannot be used."""


@runtime_checkable
class TimeStretchBackend(Protocol):
    """File-based pitch-preserving stretch/warp backend."""

    def available(self) -> bool:
        """Return whether the backend executable is usable."""
        ...

    def stretch(self, source: Path, destination: Path, duration_ratio: float) -> Path:
        """Stretch ``source`` by ``duration_ratio`` (new/old) into ``destination``."""
        ...

    def warp(
        self,
        source: Path,
        destination: Path,
        points: list[WarpPoint],
    ) -> Path:
        """Warp ``source`` using sample-frame warp points into ``destination``."""
        ...


__all__ = ["BackendUnavailableError", "TimeStretchBackend"]
