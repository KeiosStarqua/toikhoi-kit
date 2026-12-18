"""Quality checks for corrected vocal audio: pitch, clicks, clipping and timing."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from ...core import AudioBuffer


def pitch_error_cents(
    original_hz: np.ndarray | Sequence[float] | float,
    corrected_hz: np.ndarray | Sequence[float] | float,
) -> np.ndarray:
    """Signed pitch deviation in cents: ``1200 * log2(corrected / original)``."""
    orig = np.asarray(original_hz, dtype=np.float64)
    corr = np.asarray(corrected_hz, dtype=np.float64)
    orig, corr = np.broadcast_arrays(orig, corr)
    out = np.full(orig.shape, np.nan, dtype=np.float64)
    valid = np.isfinite(orig) & np.isfinite(corr) & (orig > 0.0) & (corr > 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        out[valid] = 1200.0 * np.log2(corr[valid] / orig[valid])
    return out


def extract_pitch_contour(
    audio: AudioBuffer,
    *,
    hop_length: int = 256,
    frame_length: int = 2048,
    fmin: float = 65.0,
    fmax: float = 1000.0,
) -> dict[str, np.ndarray]:
    """Estimate a YIN pitch contour in Hz with unvoiced frames marked NaN."""
    if audio.sample_rate <= 0 or audio.frames == 0:
        return {"times": np.zeros(0), "hz": np.zeros(0)}
    mono = audio.to_mono().data[0].astype(np.float32)
    if float(np.max(np.abs(mono))) <= 1e-8:
        return {"times": np.zeros(0), "hz": np.zeros(0)}
    import librosa

    sr = audio.sample_rate
    n_fft = int(min(frame_length, max(64, 1 << math.floor(math.log2(max(64, audio.frames))))))
    hop = max(1, min(int(hop_length), n_fft))
    nyquist_limit = sr / 2.0 - 1.0
    fmax_use = float(min(fmax, nyquist_limit))
    fmin_use = float(min(fmin, fmax_use / 2.0))
    hz = np.asarray(
        librosa.yin(
            mono,
            fmin=fmin_use,
            fmax=fmax_use,
            sr=sr,
            frame_length=n_fft,
            hop_length=hop,
            center=True,
        ),
        dtype=np.float64,
    )
    rms = np.asarray(
        librosa.feature.rms(y=mono, frame_length=n_fft, hop_length=hop, center=True)[0],
        dtype=np.float64,
    )
    n = min(hz.size, rms.size)
    hz = hz[:n]
    rms = rms[:n]
    times = np.arange(n, dtype=np.float64) * hop / float(sr)
    if n == 0:
        return {"times": times, "hz": hz}
    floor = max(1e-5, 0.05 * float(np.max(rms)))
    voiced = np.isfinite(hz) & (hz >= fmin_use) & (hz <= fmax_use) & (rms >= floor)
    hz = np.where(voiced, hz, np.nan)
    return {"times": times, "hz": hz}


def _contour_from(
    value: AudioBuffer | Mapping[str, Any] | np.ndarray | Sequence[float],
) -> tuple[np.ndarray, np.ndarray | None]:
    if isinstance(value, AudioBuffer):
        contour = extract_pitch_contour(value)
        return contour["hz"], contour["times"]
    if isinstance(value, Mapping):
        hz_value = value.get("hz", value.get("pitch_hz", value.get("f0")))
        if hz_value is None:
            raise ValueError("pitch contour mapping needs an 'hz' array")
        hz = np.asarray(hz_value, dtype=np.float64).reshape(-1)
        times_value = value.get("times", value.get("time"))
        times = (
            None if times_value is None else np.asarray(times_value, dtype=np.float64).reshape(-1)
        )
        return hz, times
    return np.asarray(value, dtype=np.float64).reshape(-1), None


def _warped_corrected(
    warp_map: Any,
    orig_times: np.ndarray | None,
    corr_times: np.ndarray | None,
    n_orig: int,
    n_corr: int,
) -> np.ndarray:
    index_grid = np.arange(n_orig, dtype=np.float64)
    if callable(warp_map):
        mapped = np.asarray(warp_map(index_grid), dtype=np.float64).reshape(-1)
    elif isinstance(warp_map, Mapping):
        src_key = next(
            (k for k in ("source", "original", "source_index", "source_indices") if k in warp_map),
            None,
        )
        tgt_key = next(
            (k for k in ("target", "corrected", "target_index", "target_indices") if k in warp_map),
            None,
        )
        if src_key is None or tgt_key is None:
            raise ValueError("warp_map mapping needs source and target entries")
        src = np.asarray(warp_map[src_key], dtype=np.float64).reshape(-1)
        tgt = np.asarray(warp_map[tgt_key], dtype=np.float64).reshape(-1)
        mapped = np.interp(index_grid, src, tgt)
    elif (
        isinstance(warp_map, (tuple, list))
        and len(warp_map) == 2
        and np.ndim(warp_map[0]) >= 1
        and np.ndim(warp_map[1]) >= 1
    ):
        src = np.asarray(warp_map[0], dtype=np.float64).reshape(-1)
        tgt = np.asarray(warp_map[1], dtype=np.float64).reshape(-1)
        mapped = np.interp(index_grid, src, tgt)
    else:
        arr = np.asarray(warp_map, dtype=np.float64).reshape(-1)
        if arr.size != n_orig:
            raise ValueError("warp_map array length must match original contour")
        mapped = arr
    if mapped.size != n_orig:
        raise ValueError("warp_map must provide one target position per original frame")
    if corr_times is not None and orig_times is not None:
        # Positions already in frame-index space are validated against the contour length.
        pass
    mapped = mapped.astype(np.float64)
    mapped = np.where(np.isfinite(mapped), mapped, np.nan)
    return mapped


def _as_warp_point_arrays(warp_map: Any) -> tuple[np.ndarray, np.ndarray] | None:
    if isinstance(warp_map, Mapping):
        return None
    if not isinstance(warp_map, Sequence) or len(warp_map) == 0:
        return None
    first = warp_map[0]
    if hasattr(first, "source_sample") and hasattr(first, "target_sample"):
        source = np.array([float(p.source_sample) for p in warp_map], dtype=np.float64)
        target = np.array([float(p.target_sample) for p in warp_map], dtype=np.float64)
        return source, target
    if isinstance(first, Mapping) and "source_sample" in first and "target_sample" in first:
        source = np.array([float(p["source_sample"]) for p in warp_map], dtype=np.float64)
        target = np.array([float(p["target_sample"]) for p in warp_map], dtype=np.float64)
        return source, target
    return None


def compare_pitch_contours(
    original: AudioBuffer | Mapping[str, Any] | np.ndarray | Sequence[float],
    corrected: AudioBuffer | Mapping[str, Any] | np.ndarray | Sequence[float],
    warp_map: Any | None = None,
) -> dict[str, Any]:
    """Compare pitch contours in absolute cents over voiced frames."""
    orig_hz, orig_times = _contour_from(original)
    corr_hz, corr_times = _contour_from(corrected)
    if warp_map is not None:
        point_arrays = _as_warp_point_arrays(warp_map)
        if point_arrays is not None:
            if not (isinstance(original, AudioBuffer) and isinstance(corrected, AudioBuffer)):
                raise ValueError("sample warp points need AudioBuffer contours")
            source_samples, target_samples = point_arrays
            orig_dt = (
                float(orig_times[1] - orig_times[0])
                if orig_times is not None and orig_times.size > 1
                else 1.0
            )
            corr_dt = (
                float(corr_times[1] - corr_times[0])
                if corr_times is not None and corr_times.size > 1
                else 1.0
            )
            source_frames = (source_samples / float(original.sample_rate)) / orig_dt
            target_frames = (target_samples / float(corrected.sample_rate)) / corr_dt
            warp_map = (source_frames, target_frames)
    n_orig = int(orig_hz.size)
    n_corr = int(corr_hz.size)
    orig_voiced = int(np.count_nonzero(np.isfinite(orig_hz) & (orig_hz > 0.0)))
    corr_voiced = int(np.count_nonzero(np.isfinite(corr_hz) & (corr_hz > 0.0)))

    if n_orig == 0 or n_corr == 0:
        aligned_corr = np.full(n_orig, np.nan, dtype=np.float64)
    elif warp_map is not None:
        mapped = _warped_corrected(warp_map, orig_times, corr_times, n_orig, n_corr)
        inside = np.isfinite(mapped) & (mapped >= 0.0) & (mapped <= float(n_corr - 1))
        aligned_corr = np.full(n_orig, np.nan, dtype=np.float64)
        safe_positions = np.where(inside, mapped, 0.0)
        interpolated = np.interp(safe_positions, np.arange(n_corr), corr_hz)
        aligned_corr[inside] = interpolated[inside]
    elif n_orig == n_corr:
        aligned_corr = corr_hz
    else:
        grid = np.linspace(0.0, float(n_corr - 1), n_orig) if n_corr > 1 else np.zeros(n_orig)
        aligned_corr = np.interp(grid, np.arange(n_corr), corr_hz)

    valid = (
        np.isfinite(orig_hz) & (orig_hz > 0.0) & np.isfinite(aligned_corr) & (aligned_corr > 0.0)
    )
    voiced = int(np.count_nonzero(valid))
    if voiced == 0:
        return {
            "median_cents": None,
            "p95_cents": None,
            "median_absolute_cents": None,
            "p95_absolute_cents": None,
            "max_cents": None,
            "voiced_frames": 0,
            "original_voiced_frames": orig_voiced,
            "corrected_voiced_frames": corr_voiced,
        }
    abs_cents = np.abs(
        pitch_error_cents(
            orig_hz[valid],
            aligned_corr[valid],
        )
    )
    abs_cents = abs_cents[np.isfinite(abs_cents)]
    if abs_cents.size == 0:
        return {
            "median_cents": None,
            "p95_cents": None,
            "median_absolute_cents": None,
            "p95_absolute_cents": None,
            "max_cents": None,
            "voiced_frames": 0,
            "original_voiced_frames": orig_voiced,
            "corrected_voiced_frames": corr_voiced,
        }
    median = float(np.median(abs_cents))
    p95 = float(np.percentile(abs_cents, 95))
    maximum = float(np.max(abs_cents))
    return {
        "median_cents": median,
        "p95_cents": p95,
        "median_absolute_cents": median,
        "p95_absolute_cents": p95,
        "max_cents": maximum,
        "voiced_frames": int(abs_cents.size),
        "original_voiced_frames": orig_voiced,
        "corrected_voiced_frames": corr_voiced,
    }


def _single_boundary_click(
    samples: np.ndarray,
    boundary: int,
    window_samples: int,
    threshold_ratio: float,
) -> bool:
    if samples.size < 2:
        return False
    b = int(boundary)
    if b <= 0 or b >= samples.size:
        return False
    jump = abs(float(samples[b] - samples[b - 1]))
    if not math.isfinite(jump) or jump <= 1e-5:
        return False
    diffs = np.abs(np.diff(samples))
    left = diffs[max(0, b - 1 - window_samples) : b - 1]
    right = diffs[b : min(diffs.size, b + window_samples)]
    reference_values = []
    if left.size:
        reference_values.append(float(np.percentile(left, 95)))
    if right.size:
        reference_values.append(float(np.percentile(right, 95)))
    if reference_values:
        reference = max(reference_values)
    elif diffs.size > 1:
        other = np.delete(diffs, b - 1)
        reference = float(np.percentile(np.abs(other), 95)) if other.size else 0.0
    else:
        reference = 0.0
    scale = max(reference, 1e-5)
    return bool(jump >= threshold_ratio * scale)


def detect_boundary_click(
    samples: AudioBuffer | np.ndarray | Sequence[float] | float,
    boundary: int,
    window_samples: int = 240,
    threshold_ratio: float = 8.0,
) -> bool:
    """Return True when a sample boundary shows a click-like discontinuity."""
    if window_samples <= 0:
        raise ValueError("window_samples must be positive")
    if not math.isfinite(float(threshold_ratio)) or threshold_ratio <= 0.0:
        raise ValueError("threshold_ratio must be positive")
    if isinstance(samples, AudioBuffer):
        data = samples.data
    else:
        data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 0:
        return False
    if data.ndim == 1:
        return _single_boundary_click(
            data.astype(np.float64), boundary, window_samples, threshold_ratio
        )
    if data.ndim == 2:
        return any(
            _single_boundary_click(
                np.asarray(row, dtype=np.float64), boundary, window_samples, threshold_ratio
            )
            for row in data
        )
    raise ValueError("samples must be scalar, 1D or 2D")


def detect_boundary_clicks(
    audio: AudioBuffer | np.ndarray | Sequence[float],
    boundaries: Sequence[int | float],
    window_samples: int = 240,
    threshold_ratio: float = 8.0,
) -> list[int | float]:
    """Return the subset of boundaries that have a click in any channel."""
    if window_samples <= 0:
        raise ValueError("window_samples must be positive")
    if not math.isfinite(float(threshold_ratio)) or threshold_ratio <= 0.0:
        raise ValueError("threshold_ratio must be positive")
    if isinstance(audio, AudioBuffer):
        data = audio.data
    else:
        arr = np.asarray(audio, dtype=np.float64)
        if arr.ndim == 0:
            return []
        data = arr[np.newaxis, :] if arr.ndim == 1 else arr
    clicks: list[int | float] = []
    for boundary in boundaries:
        if any(
            _single_boundary_click(
                np.asarray(row, dtype=np.float64),
                int(boundary),
                window_samples,
                threshold_ratio,
            )
            for row in data
        ):
            clicks.append(boundary)
    return clicks


def check_clipping(
    audio: AudioBuffer | np.ndarray | Sequence[float],
    threshold: float = 0.999,
) -> int:
    """Count samples whose absolute amplitude reaches the clipping threshold."""
    if not math.isfinite(float(threshold)) or float(threshold) <= 0.0:
        raise ValueError("threshold must be positive and finite")
    data = audio.data if isinstance(audio, AudioBuffer) else np.asarray(audio)
    if data.size == 0:
        return 0
    return int(np.count_nonzero(np.abs(data) >= float(threshold)))


def check_duration(
    audio_or_samples: AudioBuffer | np.ndarray | Sequence[float] | int,
    expected_samples: int,
    tolerance_samples: int = 0,
) -> dict[str, Any]:
    """Compare an audio buffer or sample array length against expected frames."""
    expected = int(expected_samples)
    tolerance = int(tolerance_samples)
    if expected < 0 or tolerance < 0:
        raise ValueError("expected_samples and tolerance_samples must be non-negative")
    if isinstance(audio_or_samples, AudioBuffer):
        frames = audio_or_samples.frames
    elif isinstance(audio_or_samples, (int, np.integer)):
        frames = int(audio_or_samples)
    else:
        arr = np.asarray(audio_or_samples)
        if arr.ndim == 0:
            frames = int(arr.item())
        elif arr.ndim == 1:
            frames = int(arr.size)
        elif arr.ndim == 2:
            frames = int(arr.shape[-1])
        else:
            raise ValueError("audio samples must be scalar, 1D or 2D")
    difference = int(frames - expected)
    return _DurationCheck(
        {
            "frames": int(frames),
            "expected_samples": expected,
            "difference_samples": difference,
            "tolerance_samples": tolerance,
            "passed": bool(abs(difference) <= tolerance),
        }
    )


class _DurationCheck(dict[str, Any]):
    """Duration check metrics that are truthy only when the check passed."""

    def __bool__(self) -> bool:
        return bool(self["passed"])


def _timing_summary(value: Any) -> dict[str, float | None]:
    if isinstance(value, Mapping):
        median_raw = value.get("median_absolute_ms", value.get("median_ms"))
        p95_raw = value.get("p95_absolute_ms", value.get("p95_ms"))
        median = None if median_raw is None else float(median_raw)
        p95 = None if p95_raw is None else float(p95_raw)
        if median is None and p95 is None:
            for key in ("errors_ms", "errors", "absolute_errors_ms"):
                if key in value:
                    arr = np.asarray(value[key], dtype=np.float64).reshape(-1)
                    if arr.size == 0:
                        raise ValueError("timing error arrays must not be empty")
                    magnitudes = np.abs(arr)
                    median = float(np.median(magnitudes))
                    p95 = float(np.percentile(magnitudes, 95))
                    break
        if median is None and p95 is None:
            raise ValueError("timing report needs median_absolute_ms, p95_absolute_ms or errors")
        if not ((median is None or math.isfinite(median)) and (p95 is None or math.isfinite(p95))):
            raise ValueError("timing metrics must be finite")
        return {"median_absolute_ms": median, "p95_absolute_ms": p95}
    arr = np.asarray(value, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        raise ValueError("timing error arrays must not be empty")
    if not np.all(np.isfinite(arr)):
        raise ValueError("timing errors must be finite")
    magnitudes = np.abs(arr)
    return {
        "median_absolute_ms": float(np.median(magnitudes)),
        "p95_absolute_ms": float(np.percentile(magnitudes, 95)),
    }


def _improvement(before: float | None, after: float | None) -> float | None:
    if before is None or after is None:
        return None
    if before <= 1e-12:
        return 1.0 if after <= 1e-12 else 0.0
    return float(1.0 - after / before)


def compare_timing_before_after(
    before: Any,
    after: Any,
    min_improvement: float = 0.0,
) -> dict[str, Any]:
    """Compare timing-error reports or error arrays before and after correction."""
    min_improvement = float(min_improvement)
    if not math.isfinite(min_improvement):
        raise ValueError("min_improvement must be finite")
    if min_improvement < 0.0:
        raise ValueError("min_improvement must be non-negative")
    b = _timing_summary(before)
    a = _timing_summary(after)
    improvement_median = _improvement(b["median_absolute_ms"], a["median_absolute_ms"])
    improvement_p95 = _improvement(b["p95_absolute_ms"], a["p95_absolute_ms"])
    primary_before = b["median_absolute_ms"]
    if primary_before is None:
        primary_before = b["p95_absolute_ms"]
    primary_after = a["median_absolute_ms"]
    if primary_after is None:
        primary_after = a["p95_absolute_ms"]
    primary_improvement = _improvement(primary_before, primary_after)
    assert primary_before is not None and primary_after is not None
    assert primary_improvement is not None
    passed = bool(
        primary_improvement >= min_improvement - 1e-12 and primary_after <= primary_before + 1e-9
    )
    return {
        "before": float(primary_before),
        "after": float(primary_after),
        "improvement": float(primary_improvement),
        "before_median_ms": b["median_absolute_ms"],
        "after_median_ms": a["median_absolute_ms"],
        "improvement_median": improvement_median,
        "before_p95_ms": b["p95_absolute_ms"],
        "after_p95_ms": a["p95_absolute_ms"],
        "improvement_p95": improvement_p95,
        "min_improvement": min_improvement,
        "passed": passed,
    }


def validate_corrected_audio(
    original: AudioBuffer,
    corrected: AudioBuffer,
    boundaries: Sequence[int | float] = (),
    warp_map: Any | None = None,
    *,
    expected_samples: int | None = None,
    duration_tolerance_samples: int = 0,
    max_pitch_cents: float = 10.0,
    min_stretch_ratio: float | None = 0.90,
    max_stretch_ratio: float | None = 1.10,
    boundary_window_samples: int = 240,
    click_threshold_ratio: float = 8.0,
    clipping_threshold: float = 0.999,
    max_clipping_samples: int = 0,
    timing_before: Any | None = None,
    timing_after: Any | None = None,
    min_timing_improvement: float = 0.0,
) -> dict[str, Any]:
    """Run clipping, boundary-click, duration, pitch and timing quality checks."""
    if not isinstance(original, AudioBuffer) or not isinstance(corrected, AudioBuffer):
        raise TypeError("original and corrected must be AudioBuffer instances")
    if not math.isfinite(float(max_pitch_cents)) or float(max_pitch_cents) < 0.0:
        raise ValueError("max_pitch_cents must be non-negative and finite")
    if (
        min_stretch_ratio is not None
        and max_stretch_ratio is not None
        and (
            min_stretch_ratio <= 0.0
            or max_stretch_ratio < min_stretch_ratio
            or not (math.isfinite(min_stretch_ratio) and math.isfinite(max_stretch_ratio))
        )
    ):
        raise ValueError("stretch ratio bounds must satisfy 0 < min <= max")
    expected = original.frames if expected_samples is None else int(expected_samples)
    duration = check_duration(
        corrected,
        expected,
        tolerance_samples=duration_tolerance_samples,
    )
    stretch_ratio = corrected.frames / float(original.frames) if original.frames > 0 else 1.0
    if min_stretch_ratio is None or max_stretch_ratio is None:
        stretch_passed = True
    else:
        stretch_passed = bool(min_stretch_ratio - 1e-9 <= stretch_ratio <= max_stretch_ratio + 1e-9)

    clipping_samples = check_clipping(corrected, threshold=clipping_threshold)
    clipping_passed = bool(clipping_samples <= int(max_clipping_samples))

    boundary_list = list(boundaries)
    boundary_clicks = (
        detect_boundary_clicks(
            corrected,
            boundary_list,
            window_samples=boundary_window_samples,
            threshold_ratio=click_threshold_ratio,
        )
        if boundary_list
        else []
    )
    boundary_passed = len(boundary_clicks) == 0

    pitch = compare_pitch_contours(original, corrected, warp_map=warp_map)
    original_voiced = int(pitch["original_voiced_frames"])
    corrected_voiced = int(pitch["corrected_voiced_frames"])
    voiced_frames = int(pitch["voiced_frames"])
    pitch_median = pitch["median_cents"]
    if original_voiced == 0 and corrected_voiced == 0:
        pitch_passed = True
    elif voiced_frames == 0 or pitch_median is None:
        pitch_passed = False
    else:
        pitch_passed = bool(float(pitch_median) <= float(max_pitch_cents))

    timing: dict[str, Any] | None = None
    timing_passed = True
    if timing_before is not None or timing_after is not None:
        if timing_before is None or timing_after is None:
            raise ValueError("timing_before and timing_after must both be provided")
        timing = compare_timing_before_after(
            timing_before,
            timing_after,
            min_improvement=min_timing_improvement,
        )
        timing_passed = bool(timing["passed"])

    metrics: dict[str, Any] = {
        "clipping_samples": int(clipping_samples),
        "max_clipping_samples": int(max_clipping_samples),
        "clipping_passed": clipping_passed,
        "boundary_clicks": boundary_clicks,
        "boundary_passed": boundary_passed,
        "duration_samples": int(corrected.frames),
        "expected_samples": int(expected),
        "duration_difference_samples": int(duration["difference_samples"]),
        "duration_tolerance_samples": int(duration_tolerance_samples),
        "duration_passed": bool(duration["passed"]),
        "original_frames": int(original.frames),
        "stretch_ratio": float(stretch_ratio),
        "stretch_passed": stretch_passed,
        "pitch_median_cents": pitch_median,
        "pitch_p95_cents": pitch["p95_cents"],
        "pitch_deviation_cents": pitch_median,
        "pitch_voiced_frames": voiced_frames,
        "pitch_passed": pitch_passed,
        "pitch_checked": bool(original_voiced > 0 or corrected_voiced > 0),
        "timing": timing,
        "timing_passed": timing_passed,
    }
    passed = bool(
        clipping_passed
        and boundary_passed
        and duration["passed"]
        and stretch_passed
        and pitch_passed
        and timing_passed
    )
    return {"passed": passed, "metrics": metrics}


__all__ = [
    "check_clipping",
    "check_duration",
    "compare_pitch_contours",
    "compare_timing_before_after",
    "detect_boundary_click",
    "detect_boundary_clicks",
    "extract_pitch_contour",
    "pitch_error_cents",
    "validate_corrected_audio",
]
