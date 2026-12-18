"""Samples: ingest, analysis, chopping and metadata registry."""

from __future__ import annotations

from typing import Any

__all__ = [
    "Sample",
    "SampleRegistry",
    "SlipSoundClient",
    "SlipSoundConnection",
    "SlipSoundConnectionError",
    "SlipSoundError",
    "install_opencode_mcp",
    "load_connection",
]

_SLIP_SOUND_EXPORTS = {
    "SlipSoundClient",
    "SlipSoundConnection",
    "SlipSoundConnectionError",
    "SlipSoundError",
    "install_opencode_mcp",
    "load_connection",
}


def __getattr__(name: str) -> Any:
    if name == "SampleRegistry":
        from .registry import SampleRegistry

        globals()[name] = SampleRegistry
        return SampleRegistry
    if name == "Sample":
        from .sample import Sample

        globals()[name] = Sample
        return Sample
    if name in _SLIP_SOUND_EXPORTS:
        from . import slip_sound

        value = getattr(slip_sound, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
