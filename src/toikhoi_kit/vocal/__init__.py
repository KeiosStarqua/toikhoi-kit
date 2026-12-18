"""Vocal analysis: pitch contour, energy, phrases, breaths and mix hints."""

from __future__ import annotations

from typing import Any

__all__ = [
    "AlignmentReport",
    "EnergyCurve",
    "PitchContour",
    "SuggestedSection",
    "TimeRegion",
    "VocalAnalyzer",
    "VocalReport",
    "analyze_alignment",
    "estimate_drift",
    "estimate_phase",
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
    if name in {"AlignmentReport", "analyze_alignment", "estimate_drift", "estimate_phase"}:
        from . import alignment

        value = getattr(alignment, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
