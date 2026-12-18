"""Key estimation with chroma and Krumhansl-Schmuckler profiles."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer

_FLAT_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
_MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
)
_MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
)


def _correlation(a: np.ndarray, b: np.ndarray) -> float:
    a = a - a.mean()
    b = b - b.mean()
    denom = float(np.sqrt(np.sum(a * a) * np.sum(b * b)))
    if denom <= 1e-12:
        return -np.inf
    return float(np.sum(a * b) / denom)


def estimate_key(buffer: AudioBuffer) -> str:
    """Estimate key as e.g. ``"Db major"`` / ``"A minor"`` using chroma + K-S.

    Pitch classes use flat names consistently (C, Db, D, Eb, E, F, Gb, G, Ab,
    A, Bb, B). Silent or very short (<0.1 s) buffers fall back to ``"C major"``.
    """
    buf = ensure_buffer(buffer)
    if buf.frames == 0 or buf.duration < 0.1 or buf.peak == 0.0:
        return "C major"
    import warnings

    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    hop = 256
    with warnings.catch_warnings():
        # librosa 1.1's CQT emits a benign warning about internal block length.
        warnings.filterwarnings(
            "ignore", message=r"n_fft=\d+ is too large for input signal", category=UserWarning
        )
        chroma = librosa.feature.chroma_cqt(
            y=mono, sr=buf.sample_rate, hop_length=hop
        )
    profile = chroma.mean(axis=1).astype(np.float64)
    if float(np.sum(profile)) <= 1e-12:
        return "C major"

    best_score = -np.inf
    best_root = 0
    best_mode = "major"
    for root in range(12):
        rotated = np.roll(profile, -root)
        for mode, template in (
            ("major", _MAJOR_PROFILE),
            ("minor", _MINOR_PROFILE),
        ):
            score = _correlation(rotated, template)
            if score > best_score:
                best_score = score
                best_root = root
                best_mode = mode
    return f"{_FLAT_NAMES[best_root]} {best_mode}"
