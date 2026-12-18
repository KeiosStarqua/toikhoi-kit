"""Rhythm: step-based drum patterns, humanization and preset loading."""

from __future__ import annotations

from typing import Any

__all__ = ["DrumPattern", "list_presets", "load_preset"]


def __getattr__(name: str) -> Any:
    if name == "DrumPattern":
        from .pattern import DrumPattern

        globals()[name] = DrumPattern
        return DrumPattern
    if name in {"list_presets", "load_preset"}:
        from . import presets

        value = getattr(presets, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
