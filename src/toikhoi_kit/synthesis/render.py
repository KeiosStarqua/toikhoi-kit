"""Render beat-based drum events into an AudioBuffer."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core import SAMPLE_RATE, AudioBuffer
from ..midi import Note
from .drums import drum_hit, drum_name_for_pitch


def _load_kit_sample(value: str | Path | AudioBuffer, sample_rate: int) -> AudioBuffer:
    if isinstance(value, AudioBuffer):
        buf = value
    elif isinstance(value, (str, Path)):
        buf = AudioBuffer.load(value)
    else:
        raise TypeError(f"kit entries must be paths or AudioBuffer, got {type(value).__name__}")
    return buf if buf.sample_rate == sample_rate else buf.resample(sample_rate)


def render_drum_pattern(
    events: list[Note],
    bpm: float,
    bars: float,
    sample_rate: int = SAMPLE_RATE,
    channels: int = 2,
    kit: dict[str | int, str | Path | AudioBuffer] | None = None,
    seed: int = 0,
    beats_per_bar: float = 4.0,
) -> AudioBuffer:
    """Mix drum :class:`Note` events into a stereo/mono buffer of exact length.

    Event ``start``/``duration`` are quarter-note beats at ``bpm``. Length is
    exactly ``bars * beats_per_bar`` beats at ``sample_rate``. Unknown drum
    pitches are skipped. ``kit`` maps drum names to a file path or AudioBuffer;
    kit samples are velocity-scaled by ``velocity / 127``.
    """
    if bpm <= 0:
        raise ValueError("bpm must be positive")
    if bars < 0:
        raise ValueError("bars must be non-negative")
    if beats_per_bar <= 0:
        raise ValueError("beats_per_bar must be positive")
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if channels not in (1, 2):
        raise ValueError("channels must be 1 or 2")

    total_frames = round(bars * sample_rate * 60.0 / bpm * beats_per_bar)
    out = np.zeros((channels, total_frames), dtype=np.float32)
    if total_frames == 0:
        return AudioBuffer(out, sample_rate)

    seconds_per_beat = 60.0 / bpm
    kit = kit or {}
    for idx, event in enumerate(events):
        name = drum_name_for_pitch(event.pitch)
        if name is None:
            continue
        value = kit.get(name)
        if value is None:
            value = kit.get(str(event.pitch))
        if value is None and event.pitch in kit:
            value = kit.get(event.pitch)
        if value is None:
            hit = drum_hit(name, sample_rate=sample_rate, velocity=event.velocity, seed=seed)
        else:
            hit = _load_kit_sample(value, sample_rate)
            if event.velocity == 0:
                hit = AudioBuffer(np.zeros_like(hit.data), sample_rate)
            else:
                hit = hit.with_gain(20.0 * np.log10(event.velocity / 127.0))
        if hit.channels == 1:
            mono = hit.data[0]
            data = np.vstack([mono, mono]) if channels == 2 else mono[np.newaxis, :]
        elif channels == 1:
            data = hit.to_mono().data
        else:
            data = hit.data[:2]
        start = round(event.start * seconds_per_beat * sample_rate)
        if start >= total_frames:
            continue
        if start < 0:
            data = data[:, -start:]
            start = 0
        take = min(data.shape[1], total_frames - start)
        if take > 0:
            out[:, start : start + take] += data[:, :take]
    return AudioBuffer(out, sample_rate)


__all__ = ["render_drum_pattern"]
