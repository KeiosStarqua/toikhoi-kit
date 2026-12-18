"""Core foundation: audio buffers, timebase, tempo map and shared models."""

from .audio_buffer import AudioBuffer, mix_buffers
from .models import (
    ArrangementIR,
    AudioInfo,
    AutomationPoint,
    GenerationJob,
    MusicRequest,
    SampleMetadata,
)
from .tempo_map import TempoMap
from .timebase import (
    PPQ,
    SAMPLE_RATE,
    SUPERCLOCK_PER_SECOND,
    bars_to_samples,
    beats_to_samples,
    beats_to_seconds,
    samples_to_seconds,
    seconds_to_beats,
    seconds_to_samples,
    seconds_to_superclocks,
    seconds_to_ticks,
    superclocks_to_seconds,
)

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
