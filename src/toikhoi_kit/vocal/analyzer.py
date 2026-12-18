"""Heuristic vocal analysis built on librosa.

Honesty note: these heuristics are lightweight and deterministic, meant for
arrangement hints rather than clinical voice analysis:

* Pitch is ``librosa.pyin`` (fmin=65 Hz, fmax=1000 Hz); unvoiced frames are NaN.
* Silence is RMS below ``min(-40 dBFS, max_rms_db - 30 dB)``.
* Phrases are active regions separated by silence gaps >= ``min_silence``.
* Breath regions are active frames with high spectral flatness (noise-like).
* High-intensity regions combine RMS percentile rank (60%) with voiced pitch
  activity (40%) and require a score >= 0.65; loud unvoiced noise is not
  classified as high-intensity vocal.
"""

from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np
from librosa.util.exceptions import ParameterError
from scipy.stats import rankdata

from ..core import AudioBuffer
from .models import (
    EnergyCurve,
    PitchContour,
    SuggestedSection,
    TimeRegion,
    VocalReport,
)

Source = str | Path | AudioBuffer


def _align_float(values: np.ndarray, n: int) -> np.ndarray:
    arr = np.asarray(values, dtype=float).ravel()
    if arr.size == 0:
        return np.full(n, np.nan, dtype=float)
    if arr.size == n:
        return arr.copy()
    if arr.size == 1:
        return np.full(n, float(arr[0]), dtype=float)
    positions = np.linspace(0.0, arr.size - 1, n)
    return np.interp(positions, np.arange(arr.size), arr)


def _align_bool(values: np.ndarray, n: int) -> np.ndarray:
    arr = np.asarray(values, dtype=bool).ravel()
    if arr.size == 0:
        return np.zeros(n, dtype=bool)
    if arr.size == n:
        return arr.copy()
    if arr.size == 1:
        return np.full(n, bool(arr[0]), dtype=bool)
    idx = np.rint(np.linspace(0.0, arr.size - 1, n)).astype(int)
    return arr[idx]


def _fill_short_gaps(mask: np.ndarray, max_gap_frames: int) -> np.ndarray:
    """Fill False runs strictly between True frames when shorter than the limit."""
    out = np.asarray(mask, dtype=bool).copy()
    if max_gap_frames <= 0 or out.size == 0:
        return out
    n = out.size
    i = 0
    while i < n:
        if out[i]:
            i += 1
            continue
        j = i
        while j < n and not out[j]:
            j += 1
        if i > 0 and j < n and (j - i) < max_gap_frames:
            out[i:j] = True
        i = j
    return out


def _band_spectral_flatness(y: np.ndarray, *, sr: int, hop_length: int, n_fft: int) -> np.ndarray:
    """Spectral flatness inside a 200-3800 Hz band (robust to band-limited sources)."""
    spectrum = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop_length, center=True))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    low = 200.0
    high = min(3800.0, sr / 2.0 - 1.0)
    band = (freqs >= low) & (freqs <= high)
    magnitudes = spectrum[band] if int(np.sum(band)) >= 2 else spectrum
    epsilon = 1e-10
    arithmetic = np.mean(magnitudes, axis=0) + epsilon
    geometric = np.exp(np.mean(np.log(magnitudes + epsilon), axis=0))
    return np.clip(geometric / arithmetic, 0.0, 1.0)


def _mask_to_regions(
    mask: np.ndarray,
    scores: np.ndarray | None,
    *,
    sr: int,
    hop_length: int,
    duration: float,
    min_duration: float,
) -> list[TimeRegion]:
    regions: list[TimeRegion] = []
    n = len(mask)
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j < n and mask[j]:
            j += 1
        start = i * hop_length / sr
        end = min(duration, j * hop_length / sr)
        if end - start >= min_duration:
            score: float | None = None
            if scores is not None:
                segment = np.asarray(scores[i:j], dtype=float)
                finite = segment[np.isfinite(segment)]
                if finite.size:
                    score = float(np.mean(finite))
            regions.append(TimeRegion(start=float(start), end=float(end), score=score))
        i = j
    return regions


class VocalAnalyzer:
    """Heuristic vocal analyzer producing a :class:`VocalReport`.

    Threshold constants are class attributes so callers can inspect or subclass
    them; the defaults are documented in the module docstring.
    """

    MIN_DURATION = 0.1
    FRAME_LENGTH = 2048
    PITCH_FMIN = 65.0
    PITCH_FMAX = 1000.0
    SILENCE_FLOOR_DB = -40.0
    SILENCE_RELATIVE_DB = 30.0
    BREATH_FLATNESS_THRESHOLD = 0.30
    MIN_BREATH_DURATION = 0.12
    HIGH_INTENSITY_RMS_WEIGHT = 0.6
    HIGH_INTENSITY_VOICED_WEIGHT = 0.4
    HIGH_INTENSITY_SCORE_THRESHOLD = 0.65
    MIN_HIGH_INTENSITY_DURATION = 0.15
    MIN_PHRASE_DURATION = 0.05

    @classmethod
    def _empty_report(
        cls, duration: float, sr: int, bpm: float | None, key: str | None
    ) -> VocalReport:
        empty = np.array([], dtype=float)
        return VocalReport(
            duration=float(duration),
            sample_rate=int(sr),
            bpm=bpm,
            key=key,
            pitch_contour=PitchContour(
                time=empty.copy(),
                hz=empty.copy(),
                midi=empty.copy(),
                voiced=np.array([], dtype=bool),
            ),
            energy_curve=EnergyCurve(time=empty.copy(), rms_db=empty.copy()),
        )

    @classmethod
    def _load_mono(cls, source: Source, sr: int) -> np.ndarray:
        if isinstance(source, AudioBuffer):
            buf = source.to_mono()
            if buf.sample_rate != sr:
                buf = buf.resample(sr)
            return np.asarray(buf.data[0], dtype=np.float32)
        y, _ = librosa.load(str(source), sr=sr, mono=True)
        return np.asarray(y, dtype=np.float32)

    @classmethod
    def analyze(
        cls,
        source: Source,
        bpm: float | None = None,
        key: str | None = None,
        *,
        min_silence: float = 0.25,
        hop_length: int = 512,
        sr: int = 22050,
    ) -> VocalReport:
        """Analyze a vocal-forward audio source into phrases, breath, pitch and energy."""
        if min_silence < 0:
            raise ValueError("min_silence must be >= 0")
        if hop_length <= 0:
            raise ValueError("hop_length must be positive")
        if sr <= 0:
            raise ValueError("sr must be positive")

        y = cls._load_mono(source, sr)
        if y.size and not np.all(np.isfinite(y)):
            y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
        duration = float(y.size) / sr

        if (
            y.size == 0
            or duration < cls.MIN_DURATION
            or float(np.max(np.abs(y))) <= 1e-6
        ):
            return cls._empty_report(duration, sr, bpm, key)

        # ---- frame-wise RMS energy ------------------------------------
        rms = librosa.feature.rms(
            y=y, frame_length=cls.FRAME_LENGTH, hop_length=hop_length, center=True
        )[0]
        n_frames = int(rms.size)
        if n_frames == 0:
            return cls._empty_report(duration, sr, bpm, key)
        times = np.arange(n_frames, dtype=float) * hop_length / sr
        rms_db = 20.0 * np.log10(np.maximum(np.asarray(rms, dtype=float), 1e-10))

        # ---- pitch contour (pyin) -------------------------------------
        try:
            f0, voiced_flag, _ = librosa.pyin(
                y,
                fmin=cls.PITCH_FMIN,
                fmax=cls.PITCH_FMAX,
                sr=sr,
                frame_length=cls.FRAME_LENGTH,
                hop_length=hop_length,
            )
        except (ParameterError, ValueError, RuntimeError, TypeError, FloatingPointError):
            f0 = np.array([], dtype=float)
            voiced_flag = np.array([], dtype=bool)

        hz = _align_float(np.asarray(f0, dtype=float), n_frames)
        voiced = _align_bool(np.asarray(voiced_flag, dtype=bool), n_frames)
        voiced &= np.isfinite(hz) & (hz > 0)
        hz = np.where(voiced, hz, np.nan)
        midi = np.full(n_frames, np.nan, dtype=float)
        if np.any(voiced):
            midi[voiced] = librosa.hz_to_midi(hz[voiced])

        # ---- spectral flatness (breath heuristic) ---------------------
        try:
            flatness = _band_spectral_flatness(
                y, sr=sr, hop_length=hop_length, n_fft=cls.FRAME_LENGTH
            )
            flat = np.clip(_align_float(np.asarray(flatness, dtype=float), n_frames), 0.0, 1.0)
        except (ParameterError, ValueError, RuntimeError, TypeError, FloatingPointError):
            flat = np.zeros(n_frames, dtype=float)

        # ---- silence / active mask ------------------------------------
        threshold_db = min(cls.SILENCE_FLOOR_DB, float(np.max(rms_db)) - cls.SILENCE_RELATIVE_DB)
        silence_mask = rms_db < threshold_db
        active_mask = ~silence_mask
        if not np.any(active_mask):
            return cls._empty_report(duration, sr, bpm, key)

        max_gap_frames = round(min_silence * sr / hop_length)
        min_silence_duration = max(min_silence, 0.02)

        silence_regions = _mask_to_regions(
            silence_mask,
            rms_db,
            sr=sr,
            hop_length=hop_length,
            duration=duration,
            min_duration=min_silence_duration,
        )

        # ---- phrases (active runs merged across short silence) --------
        phrase_mask = _fill_short_gaps(active_mask, max_gap_frames)
        phrases = _mask_to_regions(
            phrase_mask,
            voiced.astype(float),
            sr=sr,
            hop_length=hop_length,
            duration=duration,
            min_duration=cls.MIN_PHRASE_DURATION,
        )

        # ---- breath regions -------------------------------------------
        breath_mask = active_mask & (flat >= cls.BREATH_FLATNESS_THRESHOLD)
        breath_mask = _fill_short_gaps(breath_mask, round(0.05 * sr / hop_length))
        breath_regions = _mask_to_regions(
            breath_mask,
            flat,
            sr=sr,
            hop_length=hop_length,
            duration=duration,
            min_duration=cls.MIN_BREATH_DURATION,
        )

        # ---- high-intensity vocal regions -----------------------------
        energy_rank = np.zeros(n_frames, dtype=float)
        active_idx = np.flatnonzero(active_mask)
        energy_rank[active_idx] = rankdata(rms_db[active_idx], method="average") / float(
            active_idx.size
        )
        intensity_score = (
            cls.HIGH_INTENSITY_RMS_WEIGHT * energy_rank
            + cls.HIGH_INTENSITY_VOICED_WEIGHT * voiced.astype(float)
        )
        high_mask = active_mask & (intensity_score >= cls.HIGH_INTENSITY_SCORE_THRESHOLD)
        high_mask = _fill_short_gaps(high_mask, round(0.08 * sr / hop_length))
        high_intensity_regions = _mask_to_regions(
            high_mask,
            intensity_score,
            sr=sr,
            hop_length=hop_length,
            duration=duration,
            min_duration=cls.MIN_HIGH_INTENSITY_DURATION,
        )

        # ---- mix suggestions ------------------------------------------
        suggested_sections: list[SuggestedSection] = []
        for region in high_intensity_regions:
            score_text = f"{region.score:.2f}" if region.score is not None else "n/a"
            suggested_sections.append(
                SuggestedSection(
                    start=region.start,
                    end=region.end,
                    suggestion=(
                        "reduce instrument density / automate mix "
                        "(about -2 dB around the vocal) to leave space"
                    ),
                    reason=(
                        "high combined vocal intensity "
                        f"(score {score_text}, RMS percentile rank + voiced pitch)"
                    ),
                )
            )
        if not suggested_sections and phrases:
            def _phrase_energy(region: TimeRegion) -> float:
                i0 = int(region.start * sr / hop_length)
                i1 = max(i0 + 1, round(region.end * sr / hop_length))
                segment = rms_db[i0:min(i1, n_frames)]
                return float(np.mean(segment)) if segment.size else float("-inf")

            loudest = max(phrases, key=_phrase_energy)
            suggested_sections.append(
                SuggestedSection(
                    start=loudest.start,
                    end=loudest.end,
                    suggestion="automate dynamics / check vocal level against the instrument bed",
                    reason="loudest active phrase; no sustained high-intensity voiced section found",
                )
            )

        return VocalReport(
            duration=duration,
            sample_rate=int(sr),
            bpm=bpm,
            key=key,
            pitch_contour=PitchContour(time=times.copy(), hz=hz, midi=midi, voiced=voiced),
            energy_curve=EnergyCurve(time=times.copy(), rms_db=rms_db),
            phrases=phrases,
            breath_regions=breath_regions,
            silence_regions=silence_regions,
            high_intensity_regions=high_intensity_regions,
            suggested_sections=suggested_sections,
        )
