"""Timebase constants and sample-accurate conversions.

All SDK timebases use a canonical audio sample rate of 48 kHz and Ardour's
960 PPQ / 282,240,000 superclock-per-second notation.
"""

from __future__ import annotations

SAMPLE_RATE = 48_000
PPQ = 960
TICKS_PER_BEAT = PPQ
SUPERCLOCK_PER_SECOND = 282_240_000
SUPERCLOCK_PER_SAMPLE = SUPERCLOCK_PER_SECOND // SAMPLE_RATE  # 5,880 at 48 kHz


def seconds_to_samples(seconds: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Convert seconds to the nearest sample index."""
    return round(seconds * sample_rate)


def samples_to_seconds(samples: int, sample_rate: int = SAMPLE_RATE) -> float:
    """Convert samples to seconds."""
    return samples / sample_rate


def beats_to_seconds(beats: float, bpm: float) -> float:
    """Convert quarter-note beats to seconds at a constant tempo."""
    return beats * 60.0 / bpm


def seconds_to_beats(seconds: float, bpm: float) -> float:
    """Convert seconds to quarter-note beats at a constant tempo."""
    return seconds * bpm / 60.0


def beats_to_samples(beats: float, bpm: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Convert quarter-note beats to samples."""
    return round(beats * 60.0 / bpm * sample_rate)


def bars_to_samples(
    bars: float, bpm: float, beats_per_bar: int = 4, sample_rate: int = SAMPLE_RATE
) -> int:
    """Convert bars to samples (4/4 unless beats_per_bar is given)."""
    return beats_to_samples(bars * beats_per_bar, bpm, sample_rate)


def seconds_to_superclocks(seconds: float) -> int:
    """Convert seconds to Ardour superclocks (282,240,000 per second)."""
    return round(seconds * SUPERCLOCK_PER_SECOND)


def superclocks_to_seconds(superclocks: int) -> float:
    """Convert Ardour superclocks to seconds."""
    return superclocks / SUPERCLOCK_PER_SECOND


def seconds_to_ticks(seconds: float, bpm: float, ticks_per_beat: int = PPQ) -> int:
    """Convert seconds to MIDI ticks at a constant tempo."""
    return round(seconds_to_beats(seconds, bpm) * ticks_per_beat)
