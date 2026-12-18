"""Mixing utilities: gain staging, sidechain ducking, automation and summing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from scipy.signal import lfilter

from toikhoi_kit.core import AudioBuffer, AutomationPoint, mix_buffers

#: Gain staging is clamped so nearly-silent tracks do not get an extreme boost.
GAIN_STAGE_MIN_DB = -24.0
GAIN_STAGE_MAX_DB = 24.0
#: A track at or below this RMS is treated as silent and left at 0 dB gain.
SILENCE_RMS_DB = -100.0


def gain_stage(
    tracks: Mapping[str, AudioBuffer], target_rms_db: float = -18.0
) -> dict[str, float]:
    """Return per-track gain in dB to bring RMS to ``target_rms_db``.

    Silent/empty tracks get 0 dB; gains are clamped to [-24, +24] dB.
    """
    gains: dict[str, float] = {}
    for name, buffer in tracks.items():
        rms_db = buffer.rms_db
        if buffer.frames == 0 or rms_db <= SILENCE_RMS_DB:
            gains[name] = 0.0
            continue
        gain = float(target_rms_db - rms_db)
        gains[name] = float(np.clip(gain, GAIN_STAGE_MIN_DB, GAIN_STAGE_MAX_DB))
    return gains


def apply_gain_stage(
    tracks: Mapping[str, AudioBuffer], target_rms_db: float = -18.0
) -> dict[str, AudioBuffer]:
    """Return new buffers with :func:`gain_stage` applied per track."""
    gains = gain_stage(tracks, target_rms_db=target_rms_db)
    return {name: buffer.with_gain(gains[name]) for name, buffer in tracks.items()}


def _one_pole(signal: np.ndarray, tau_seconds: float, sample_rate: int) -> np.ndarray:
    if tau_seconds <= 0.0:
        return signal.copy()
    alpha = 1.0 - np.exp(-1.0 / (tau_seconds * sample_rate))
    return lfilter([alpha], [1.0, -(1.0 - alpha)], signal)


def sidechain_duck(
    target: AudioBuffer,
    trigger: AudioBuffer,
    depth_db: float = -6.0,
    attack_ms: float = 5.0,
    release_ms: float = 120.0,
    threshold_db: float = -30.0,
) -> AudioBuffer:
    """Duck ``target`` while ``trigger`` peaks above ``threshold_db``.

    The trigger is resampled to the target's rate and aligned from t=0 (padded
    with silence or truncated to the target length). ``depth_db`` is negative;
    ``0`` returns an unprocessed copy. Returns a new buffer of the same shape
    and sample rate as ``target``.
    """
    if depth_db > 0.0:
        raise ValueError("depth_db must be <= 0")
    if attack_ms < 0.0 or release_ms < 0.0:
        raise ValueError("attack_ms and release_ms must be >= 0")
    if depth_db == 0.0 or target.frames == 0:
        return target.copy()

    trig = trigger
    if trig.sample_rate != target.sample_rate:
        trig = trig.resample(target.sample_rate)
    frames = target.frames
    if trig.frames >= frames:
        trig_data = trig.data[:, :frames]
    else:
        trig_data = np.pad(trig.data, ((0, 0), (0, frames - trig.frames)))

    amplitude = np.max(np.abs(trig_data), axis=0) if trig.channels else np.zeros(frames)
    threshold_amp = float(10.0 ** (threshold_db / 20.0))
    gate = (amplitude > threshold_amp).astype(np.float64)
    if not np.any(gate):
        return target.copy()

    sr = target.sample_rate
    attack = _one_pole(gate, attack_ms / 1000.0, sr)
    release = _one_pole(gate, release_ms / 1000.0, sr)
    if attack_ms <= release_ms:
        envelope = np.maximum(attack, release)
    else:
        envelope = np.minimum(attack, release)
    gain_linear = np.power(10.0, (depth_db * envelope) / 20.0).astype(np.float32)
    return AudioBuffer(target.data * gain_linear[np.newaxis, :], sr)


def _parse_automation_point(point: Any, parameter: str) -> tuple[float, float] | None:
    if isinstance(point, AutomationPoint):
        return float(point.time), float(point.value)
    if isinstance(point, Mapping):
        if "parameter" in point and point["parameter"] != parameter:
            return None
        if "time" not in point or "value" not in point:
            raise ValueError("automation mapping needs 'time' and 'value'")
        return float(point["time"]), float(point["value"])
    if isinstance(point, (tuple, list)) and len(point) == 2:
        return float(point[0]), float(point[1])
    raise ValueError(f"unsupported automation point: {point!r}")


def apply_automation(
    buffer: AudioBuffer,
    points: Sequence[tuple[float, float] | AutomationPoint | Mapping[str, Any]],
    parameter: str = "gain_db",
    default_db: float = 0.0,
) -> AudioBuffer:
    """Apply linear-interpolated gain automation over the whole buffer.

    Point times are seconds; values are dB for ``gain_db``. Values are held
    before the first point and after the last. No points applies ``default_db``.
    Unknown parameters raise ``ValueError``; mapping points for another
    parameter are ignored.
    """
    if parameter != "gain_db":
        raise ValueError(f"unknown automation parameter: {parameter!r}")
    parsed: list[tuple[float, float]] = []
    for point in points:
        item = _parse_automation_point(point, parameter)
        if item is not None:
            parsed.append(item)
    if not parsed or buffer.frames == 0:
        return buffer.with_gain(default_db) if buffer.frames else buffer.copy()

    parsed.sort(key=lambda item: item[0])
    times = np.array([item[0] for item in parsed], dtype=np.float64)
    values = np.array([item[1] for item in parsed], dtype=np.float64)
    sample_times = np.arange(buffer.frames, dtype=np.float64) / buffer.sample_rate
    gain_db = np.interp(sample_times, times, values, left=values[0], right=values[-1])
    gain_linear = np.power(10.0, gain_db / 20.0).astype(np.float32)
    return AudioBuffer(buffer.data * gain_linear[np.newaxis, :], buffer.sample_rate)


def mix_tracks(
    tracks: Mapping[str, AudioBuffer],
    gains_db: Mapping[str, float] | None = None,
    target_rms_db: float | None = None,
) -> AudioBuffer:
    """Mix named tracks, aligning channels and lengths from t=0.

    All tracks are resampled to the highest input sample rate; shorter tracks
    are padded with silence and mono tracks are widened for wider mixes. When
    ``target_rms_db`` is set, per-track gain staging is added to ``gains_db``.
    """
    if not tracks:
        raise ValueError("mix_tracks requires at least one track")
    if gains_db is not None:
        unknown = set(gains_db) - set(tracks)
        if unknown:
            raise ValueError(f"gains_db references unknown tracks: {sorted(unknown)}")
    combined = {name: float(gains_db.get(name, 0.0)) if gains_db else 0.0 for name in tracks}
    if target_rms_db is not None:
        stage = gain_stage(tracks, target_rms_db=target_rms_db)
        for name in combined:
            combined[name] += stage[name]
    sample_rate = max(buffer.sample_rate for buffer in tracks.values())
    aligned = [
        buffer if buffer.sample_rate == sample_rate else buffer.resample(sample_rate)
        for buffer in tracks.values()
    ]
    return mix_buffers(aligned, gains_db=[combined[name] for name in tracks])


def analyze_mix(tracks: Mapping[str, AudioBuffer]) -> dict[str, Any]:
    """Return per-track and summed-mix loudness/peak statistics."""
    if not tracks:
        raise ValueError("analyze_mix requires at least one track")

    def stats(buffer: AudioBuffer) -> dict[str, Any]:
        return {
            "rms_db": buffer.rms_db,
            "peak_db": buffer.peak_db,
            "lufs": buffer.lufs,
            "duration": buffer.duration,
            "channels": buffer.channels,
            "sample_rate": buffer.sample_rate,
        }

    mixed = mix_tracks(tracks)
    return {
        "tracks": {name: stats(buffer) for name, buffer in tracks.items()},
        "mix": stats(mixed),
    }
