"""Vocal feature extraction: STFT spectral flux, RMS rise, pitch change and flatness."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..analyzer import _align_bool, _align_float

# Onset score weights from the alignment design: O(t) = 0.5F + 0.3E + 0.2P.
ONSET_WEIGHTS = (0.5, 0.3, 0.2)


@dataclass(frozen=True)
class VocalFeatures:
    """Frame-wise normalized features on a common time grid."""

    times: np.ndarray
    spectral_flux: np.ndarray
    energy_rise: np.ndarray
    pitch_change: np.ndarray
    onset_score: np.ndarray
    rms: np.ndarray
    flatness: np.ndarray
    voiced: np.ndarray
    hop_seconds: float


def _normalize(values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return arr
    arr = np.maximum(arr, 0.0)
    peak = float(np.max(arr))
    return arr / peak if peak > 1e-12 else np.zeros_like(arr)


def extract_features(
    y: np.ndarray,
    sr: int,
    *,
    hop_length: int = 120,
    n_fft: int = 1024,
    pitch_frame_length: int = 2048,
    pitch_fmin: float = 65.0,
    pitch_fmax: float = 1000.0,
) -> VocalFeatures:
    """Extract normalized onset features from a mono float signal."""
    import librosa
    from librosa.util.exceptions import ParameterError

    if sr <= 0:
        raise ValueError("sr must be positive")
    if hop_length <= 0:
        raise ValueError("hop_length must be positive")
    mono = np.asarray(y, dtype=np.float32).ravel()
    empty = np.zeros(0, dtype=np.float64)
    if mono.size == 0 or not np.any(np.abs(mono) > 1e-6):
        return VocalFeatures(
            empty, empty, empty, empty, empty, empty, empty, np.zeros(0, dtype=bool), 0.0
        )
    mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)

    n_fft = max(256, min(int(n_fft), 1 << max(8, int(np.floor(np.log2(mono.size))))))
    stft = np.abs(librosa.stft(mono, n_fft=n_fft, hop_length=hop_length, center=True))
    n_frames = int(stft.shape[1])
    times = np.arange(n_frames, dtype=np.float64) * hop_length / sr

    log_mag = np.log1p(100.0 * stft)
    flux = np.zeros(n_frames, dtype=np.float64)
    if n_frames > 1:
        flux[1:] = np.sum(np.maximum(0.0, np.diff(log_mag, axis=1)), axis=0)

    rms = np.asarray(
        librosa.feature.rms(y=mono, frame_length=n_fft, hop_length=hop_length, center=True)[0],
        dtype=np.float64,
    )
    rms = _align_float(rms, n_frames)
    energy_rise = np.zeros(n_frames, dtype=np.float64)
    if n_frames > 1:
        energy_rise[1:] = np.maximum(0.0, np.diff(rms))

    try:
        f0, voiced_flag, _ = librosa.pyin(
            mono,
            fmin=pitch_fmin,
            fmax=pitch_fmax,
            sr=sr,
            frame_length=pitch_frame_length,
            hop_length=hop_length,
        )
        hz = _align_float(np.asarray(f0, dtype=float), n_frames)
        voiced = _align_bool(np.asarray(voiced_flag, dtype=bool), n_frames)
    except (ParameterError, ValueError, RuntimeError, TypeError, FloatingPointError):
        hz = np.full(n_frames, np.nan)
        voiced = np.zeros(n_frames, dtype=bool)
    voiced &= np.isfinite(hz) & (hz > 0.0)

    pitch_change = np.zeros(n_frames, dtype=np.float64)
    rms_peak = float(np.max(rms)) if rms.size else 0.0
    if n_frames > 1 and rms_peak > 0.0:
        active = rms >= 0.02 * rms_peak
        both = voiced[1:] & voiced[:-1] & active[1:] & active[:-1]
        semitones = np.zeros(n_frames - 1, dtype=np.float64)
        # Ignore pyin vibrato/jitter below half a semitone.
        raw = np.abs(12.0 * np.log2(hz[1:][both] / hz[:-1][both]))
        semitones[both] = np.where(raw >= 0.5, np.clip(raw, 0.0, 12.0), 0.0)
        pitch_change[1:] = semitones

    try:
        flatness = np.asarray(
            librosa.feature.spectral_flatness(
                y=mono, n_fft=n_fft, hop_length=hop_length, center=True
            )[0],
            dtype=np.float64,
        )
        flatness = np.clip(_align_float(flatness, n_frames), 0.0, 1.0)
    except (ParameterError, ValueError, RuntimeError, TypeError, FloatingPointError):
        flatness = np.zeros(n_frames, dtype=np.float64)

    flux_n = _normalize(flux)
    energy_n = _normalize(energy_rise)
    pitch_peak = float(np.max(pitch_change)) if pitch_change.size else 0.0
    pitch_n = np.clip(pitch_change / max(pitch_peak, 2.0), 0.0, 1.0)
    w_f, w_e, w_p = ONSET_WEIGHTS
    score = w_f * flux_n + w_e * energy_n + w_p * pitch_n
    return VocalFeatures(
        times=times,
        spectral_flux=flux_n,
        energy_rise=energy_n,
        pitch_change=pitch_n,
        onset_score=_normalize(score),
        rms=rms,
        flatness=flatness,
        voiced=voiced,
        hop_seconds=hop_length / sr,
    )
