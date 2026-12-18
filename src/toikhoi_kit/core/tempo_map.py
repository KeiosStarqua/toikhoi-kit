"""Constant-tempo map used to convert between bars, beats, seconds and samples."""

from __future__ import annotations

from dataclasses import dataclass

from .timebase import SAMPLE_RATE, bars_to_samples, beats_to_samples, beats_to_seconds


@dataclass(frozen=True)
class TempoMap:
    """A constant tempo grid in 4/4 (or ``beats_per_bar``) meter."""

    bpm: float = 120.0
    beats_per_bar: int = 4
    sample_rate: int = SAMPLE_RATE

    def __post_init__(self) -> None:
        if self.bpm <= 0:
            raise ValueError("bpm must be positive")
        if self.beats_per_bar <= 0:
            raise ValueError("beats_per_bar must be positive")
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")

    @property
    def seconds_per_beat(self) -> float:
        return 60.0 / self.bpm

    @property
    def samples_per_beat(self) -> float:
        return self.seconds_per_beat * self.sample_rate

    @property
    def samples_per_bar(self) -> float:
        return self.samples_per_beat * self.beats_per_bar

    @property
    def seconds_per_bar(self) -> float:
        return self.seconds_per_beat * self.beats_per_bar

    def beats_to_seconds(self, beats: float) -> float:
        return beats_to_seconds(beats, self.bpm)

    def seconds_to_beats(self, seconds: float) -> float:
        return seconds / self.seconds_per_beat

    def beats_to_samples(self, beats: float) -> int:
        return beats_to_samples(beats, self.bpm, self.sample_rate)

    def samples_to_beats(self, samples: float) -> float:
        return samples / self.samples_per_beat

    def bars_to_samples(self, bars: float) -> int:
        return bars_to_samples(bars, self.bpm, self.beats_per_bar, self.sample_rate)

    def samples_to_bars(self, samples: float) -> float:
        return samples / self.samples_per_bar

    def bar_time(self, bar: float) -> float:
        """Start time in seconds of a zero-based bar index."""
        return bar * self.seconds_per_bar

    def beat_time(self, beat: float) -> float:
        """Time in seconds of a zero-based quarter-note beat."""
        return self.beats_to_seconds(beat)
