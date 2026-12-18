"""Step-based drum pattern builder and deterministic humanization."""

from __future__ import annotations

from collections.abc import Iterable
from numbers import Integral
from pathlib import Path
from typing import cast

import numpy as np

from ..core import AudioBuffer
from ..midi import Note, write_midi
from ..synthesis import DRUM_NOTES, render_drum_pattern

_TOM_NAMES = ("tom_low", "tom_mid", "tom_high")


def _canonical_instrument(instrument: str) -> str:
    if instrument == "tom":
        return "tom_mid"
    if instrument not in DRUM_NOTES:
        available = ", ".join(sorted(DRUM_NOTES))
        raise ValueError(f"unknown drum instrument {instrument!r}; expected one of: {available}")
    return instrument


def _normalize_steps(steps: int | Iterable[int] | None, max_steps: int) -> list[int]:
    if steps is None:
        return []
    if isinstance(steps, (str, bytes)):
        raise ValueError("steps must be an integer or an iterable of integers")  # noqa: TRY004
    if isinstance(steps, Integral) and not isinstance(steps, bool):
        values = [int(steps)]
    else:
        try:
            values = list(cast(Iterable[int], steps))
        except TypeError as exc:
            raise ValueError("steps must be an integer or an iterable of integers") from exc
    out: list[int] = []
    for step in values:
        if isinstance(step, bool) or not isinstance(step, Integral):
            raise ValueError(f"step index must be an integer, got {step!r}")  # noqa: TRY004
        idx = int(step)
        if idx < 0:
            raise ValueError(f"step index must be non-negative, got {idx}")
        if idx >= max_steps:
            raise ValueError(f"step index {idx} out of range 0..{max_steps - 1}")
        out.append(idx)
    return out


class DrumPattern:
    """A deterministic step-sequenced drum pattern.

    Steps are 0-based across the whole pattern (``bars * steps_per_bar``).
    Setter methods mutate and return ``self``; :meth:`humanize` returns a new
    pattern with deterministic per-event timing/velocity variation.
    """

    bpm: float
    bars: int
    steps_per_bar: int
    beats_per_bar: int
    seed: int

    def __init__(
        self,
        bpm: float = 120.0,
        bars: int = 2,
        steps_per_bar: int = 16,
        beats_per_bar: int = 4,
        seed: int = 0,
    ) -> None:
        if bpm <= 0:
            raise ValueError("bpm must be positive")
        if not isinstance(bars, Integral) or isinstance(bars, bool) or bars < 1:
            raise ValueError("bars must be a positive integer")
        if not isinstance(steps_per_bar, Integral) or steps_per_bar < 1:
            raise ValueError("steps_per_bar must be a positive integer")
        if beats_per_bar <= 0:
            raise ValueError("beats_per_bar must be positive")
        if seed < 0:
            raise ValueError("seed must be >= 0")
        self.bpm = float(bpm)
        self.bars = int(bars)
        self.steps_per_bar = int(steps_per_bar)
        self.beats_per_bar = int(beats_per_bar)
        self.seed = int(seed)
        self._notes: dict[str, dict[int, int]] = {}
        self._humanize: tuple[float, float, int] | None = None

    @property
    def total_steps(self) -> int:
        return self.bars * self.steps_per_bar

    def _clone(self) -> DrumPattern:
        other = DrumPattern(
            bpm=self.bpm,
            bars=self.bars,
            steps_per_bar=self.steps_per_bar,
            beats_per_bar=self.beats_per_bar,
            seed=self.seed,
        )
        other._notes = {inst: dict(steps) for inst, steps in self._notes.items()}
        other._humanize = self._humanize
        return other

    def _set(self, instrument: str, steps, velocity: int) -> DrumPattern:
        if isinstance(velocity, bool) or not isinstance(velocity, Integral):
            raise ValueError("velocity must be an integer 0..127")  # noqa: TRY004
        vel = int(velocity)
        if not 0 <= vel <= 127:
            raise ValueError("velocity must be 0..127")
        inst = _canonical_instrument(instrument)
        indices = _normalize_steps(steps, self.total_steps)
        bucket = self._notes.setdefault(inst, {})
        for step in indices:
            bucket[step] = vel
        return self

    # ---- instrument setters ------------------------------------------
    def kick(self, steps) -> DrumPattern:
        return self._set("kick", steps, 100)

    def snare(self, steps) -> DrumPattern:
        return self._set("snare", steps, 100)

    def clap(self, steps) -> DrumPattern:
        return self._set("clap", steps, 100)

    def hihat(self, steps) -> DrumPattern:
        return self._set("hihat", steps, 100)

    def open_hat(self, steps) -> DrumPattern:
        return self._set("open_hat", steps, 100)

    def crash(self, steps) -> DrumPattern:
        return self._set("crash", steps, 100)

    def ride(self, steps) -> DrumPattern:
        return self._set("ride", steps, 100)

    def tom(self, steps, name: str = "tom_low") -> DrumPattern:
        if name not in _TOM_NAMES:
            raise ValueError(f"tom name must be one of {', '.join(_TOM_NAMES)}")
        return self._set(name, steps, 100)

    def set(self, instrument: str, steps, velocity: int = 100) -> DrumPattern:
        return self._set(instrument, steps, velocity)

    # ---- humanization -------------------------------------------------
    def humanize(
        self,
        timing_ms: float = 8.0,
        velocity_percent: float = 12.0,
        seed: int = 42,
    ) -> DrumPattern:
        """Return a copy with deterministic timing/velocity variation.

        Timing offsets are within +/-``timing_ms`` and velocity varies within
        +/-``velocity_percent`` percent. The receiver is not mutated.
        """
        if timing_ms < 0 or velocity_percent < 0:
            raise ValueError("humanize amounts must be non-negative")
        if velocity_percent > 100:
            raise ValueError("velocity_percent must be <= 100")
        if seed < 0:
            raise ValueError("seed must be >= 0")
        other = self._clone()
        other._humanize = (float(timing_ms), float(velocity_percent), int(seed))
        return other

    # ---- events / output ---------------------------------------------
    def events(self) -> list[Note]:
        """Return beat-based MIDI notes for the pattern."""
        entries: list[tuple[int, str, int, int]] = []
        for inst, steps in self._notes.items():
            for step, vel in steps.items():
                entries.append((step, inst, DRUM_NOTES[inst], vel))
        entries.sort(key=lambda item: (item[0], item[2], item[1]))

        rng = np.random.default_rng(self._humanize[2]) if self._humanize else None
        timing_ms, velocity_percent = (
            (self._humanize[0], self._humanize[1]) if self._humanize else (0.0, 0.0)
        )
        notes: list[Note] = []
        for step, _inst, pitch, velocity in entries:
            beat = step * self.beats_per_bar / self.steps_per_bar
            vel = velocity
            if rng is not None:
                timing_u = float(rng.uniform(-1.0, 1.0))
                vel_u = float(rng.uniform(-1.0, 1.0))
                offset_beats = (timing_ms / 1000.0) * (self.bpm / 60.0) * timing_u
                beat = max(0.0, beat + offset_beats)
                vel = round(velocity * (1.0 + vel_u * velocity_percent / 100.0))
                vel = int(np.clip(vel, 1, 127))
            notes.append(Note(start=beat, duration=0.25, pitch=pitch, velocity=vel))
        notes.sort(key=lambda n: (n.start, n.pitch))
        return notes

    def export_midi(self, path: str | Path, ticks_per_beat: int = 960) -> Path:
        """Write the pattern as a drum-track Standard MIDI File."""
        return write_midi(
            path,
            self.events(),
            bpm=self.bpm,
            is_drum=True,
            name="Drums",
            ticks_per_beat=ticks_per_beat,
        )

    def render(
        self,
        kit: dict | None = None,
        sample_rate: int = 48000,
        channels: int = 2,
        seed: int | None = None,
    ) -> AudioBuffer:
        """Render the pattern to audio via :func:`render_drum_pattern`."""
        return render_drum_pattern(
            self.events(),
            self.bpm,
            self.bars,
            sample_rate=sample_rate,
            channels=channels,
            kit=kit,
            seed=self.seed if seed is None else seed,
            beats_per_bar=self.beats_per_bar,
        )

    def __repr__(self) -> str:
        return (
            f"DrumPattern(bpm={self.bpm:g}, bars={self.bars}, "
            f"steps_per_bar={self.steps_per_bar}, instruments={sorted(self._notes)})"
        )


__all__ = ["DrumPattern"]
