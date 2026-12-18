"""Pluggable time-stretch backends for vocal alignment warping."""

from __future__ import annotations

from .base import BackendUnavailableError, TimeStretchBackend
from .rubberband import RubberBandBackend

__all__ = ["BackendUnavailableError", "RubberBandBackend", "TimeStretchBackend"]
