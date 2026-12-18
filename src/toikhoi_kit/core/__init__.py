"""Core foundation: audio buffers, timebase, tempo map and shared models."""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "AudioBuffer": "audio_buffer",
    "mix_buffers": "audio_buffer",
    "ArrangementIR": "models",
    "AudioInfo": "models",
    "AutomationPoint": "models",
    "GenerationJob": "models",
    "MusicRequest": "models",
    "SampleMetadata": "models",
    "TempoMap": "tempo_map",
    "PPQ": "timebase",
    "SAMPLE_RATE": "timebase",
    "SUPERCLOCK_PER_SECOND": "timebase",
    "bars_to_samples": "timebase",
    "beats_to_samples": "timebase",
    "beats_to_seconds": "timebase",
    "samples_to_seconds": "timebase",
    "seconds_to_beats": "timebase",
    "seconds_to_samples": "timebase",
    "seconds_to_superclocks": "timebase",
    "seconds_to_ticks": "timebase",
    "superclocks_to_seconds": "timebase",
}

__all__ = [
    "PPQ",
    "SAMPLE_RATE",
    "SUPERCLOCK_PER_SECOND",
    "ArrangementIR",
    "AudioBuffer",
    "AudioInfo",
    "AutomationPoint",
    "GenerationJob",
    "MusicRequest",
    "SampleMetadata",
    "TempoMap",
    "bars_to_samples",
    "beats_to_samples",
    "beats_to_seconds",
    "mix_buffers",
    "samples_to_seconds",
    "seconds_to_beats",
    "seconds_to_samples",
    "seconds_to_superclocks",
    "seconds_to_ticks",
    "superclocks_to_seconds",
]


def __getattr__(name: str) -> Any:
    """Load core symbols from their submodule on first access."""
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f".{module_name}", __name__), name)
    globals()[name] = value
    return value
