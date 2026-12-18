"""Vocal analysis: pitch contour, energy, phrases, breaths and mix hints."""

from .analyzer import VocalAnalyzer
from .models import (
    EnergyCurve,
    PitchContour,
    SuggestedSection,
    TimeRegion,
    VocalReport,
)

__all__ = [
    "EnergyCurve",
    "PitchContour",
    "SuggestedSection",
    "TimeRegion",
    "VocalAnalyzer",
    "VocalReport",
]
