"""Vocal analysis: pitch contour, energy, phrases, breaths and mix hints."""

from __future__ import annotations

from typing import Any

__all__ = [
    "EnergyCurve",
    "PitchContour",
    "SuggestedSection",
    "TimeRegion",
    "VocalAnalyzer",
    "VocalReport",
]


def __getattr__(name: str) -> Any:
    if name == "VocalAnalyzer":
        from .analyzer import VocalAnalyzer

        globals()[name] = VocalAnalyzer
        return VocalAnalyzer
    if name in {"EnergyCurve", "PitchContour", "SuggestedSection", "TimeRegion", "VocalReport"}:
        from . import models

        value = getattr(models, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
