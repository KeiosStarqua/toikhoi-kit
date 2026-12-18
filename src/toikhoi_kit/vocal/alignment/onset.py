"""Vocal onset detection combining spectral flux, RMS rise and pitch change."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ...core import AudioBuffer
from .features import VocalFeatures, extract_features
from .models import VocalOnset

type Source = str | Path | AudioBuffer


def _nearest_time_index(times: np.ndarray, value: float) -> int:
    return int(np.argmin(np.abs(times - value)))


def detect_onsets_from_features(
    features: VocalFeatures,
    *,
    threshold: float = 0.12,
    min_distance_sec: float = 0.05,
    max_flatness: float = 0.35,
    min_voiced_fraction: float = 0.25,
    backtrack_frames: int = 0,
) -> list[VocalOnset]:
    """Pick vocal onsets from a combined onset envelope with breath rejection.

    Breath/noise onsets (high spectral flatness with little nearby voicing and no
    pitch-change component) are dropped; onsets keep a confidence in [0, 1].
    """
    from scipy.signal import find_peaks

    score = np.asarray(features.onset_score, dtype=np.float64)
    if score.size == 0 or not np.any(score > 0.0):
        return []
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")
    hop = float(features.hop_seconds)
    if hop <= 0.0:
        return []
    distance = max(1, round(min_distance_sec / hop))
    peaks, _ = find_peaks(score, height=threshold, distance=distance, prominence=threshold * 0.5)
    if peaks.size == 0:
        return []

    onsets: list[VocalOnset] = []
    voiced = np.asarray(features.voiced, dtype=bool)
    rms = np.asarray(features.rms, dtype=np.float64)
    n_frames = int(score.size)
    rms_peak = float(np.max(rms)) if rms.size else 0.0
    half_voiced = max(1, round(0.025 / hop))
    energy_window = max(1, round(0.08 / hop))
    for peak in peaks:
        peak = int(peak)
        local_rms = rms[max(0, peak - energy_window) : min(n_frames, peak + energy_window + 1)]
        if rms_peak <= 0.0 or float(np.max(local_rms)) < 0.02 * rms_peak:
            continue
        start = max(0, peak - int(backtrack_frames))
        # Move to the start of the rise so the time marks the syllable start.
        frame = peak
        while frame > start and score[frame - 1] <= score[frame] + 1e-9:
            frame -= 1
        if features.energy_rise[peak] >= 0.15:
            # Centered-window flux peaks a few ms early; the RMS rising edge is
            # closer to the actual syllable start for energy-driven onsets.
            edge = max(0, peak - energy_window)
            end = min(n_frames - 1, peak + energy_window)
            local_peak = edge + int(np.argmax(rms[edge : end + 1]))
            half = 0.7 * float(rms[local_peak])
            if half > 0.0:
                frame = local_peak
                while frame > edge and rms[frame - 1] >= half:
                    frame -= 1
                if abs(frame - peak) > energy_window:
                    frame = peak
        local_voiced = float(np.mean(voiced[max(0, peak - half_voiced) : peak + half_voiced + 1]))
        flux = float(features.spectral_flux[peak])
        energy = float(features.energy_rise[peak])
        pitch = float(features.pitch_change[peak])
        if (
            features.flatness[peak] > max_flatness
            and local_voiced < min_voiced_fraction
            and pitch < 0.1
        ):
            continue
        components = np.array([flux, energy, pitch], dtype=np.float64)
        strength = float(score[peak])
        agreement = float(np.max(components))
        mean_component = float(np.mean(components))
        confidence = float(
            np.clip(0.5 * strength + 0.3 * agreement + 0.2 * mean_component, 0.0, 1.0)
        )
        onsets.append(
            VocalOnset(
                time=float(features.times[frame]),
                confidence=confidence,
                spectral_flux=flux,
                energy_rise=energy,
                pitch_change=pitch,
            )
        )
    return onsets


def detect_vocal_onsets(
    source: Source,
    *,
    sr: int = 24000,
    hop_length: int = 120,
    threshold: float = 0.12,
    min_distance_sec: float = 0.05,
    max_flatness: float = 0.35,
    min_voiced_fraction: float = 0.25,
    backtrack_frames: int = 0,
) -> list[VocalOnset]:
    """Detect vocal onsets from a path or AudioBuffer."""
    if isinstance(source, AudioBuffer):
        buf = source.to_mono()
        if buf.sample_rate != sr:
            buf = buf.resample(sr)
        y = np.asarray(buf.data[0], dtype=np.float32)
    else:
        import librosa

        y, _ = librosa.load(str(source), sr=sr, mono=True)
        y = np.asarray(y, dtype=np.float32)
    features = extract_features(y, sr, hop_length=hop_length)
    return detect_onsets_from_features(
        features,
        threshold=threshold,
        min_distance_sec=min_distance_sec,
        max_flatness=max_flatness,
        min_voiced_fraction=min_voiced_fraction,
        backtrack_frames=backtrack_frames,
    )
