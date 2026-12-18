"""Piecewise time-warping, constrained target optimization and audio warping."""

from __future__ import annotations

import itertools
import math
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ...core import AudioBuffer


@dataclass(frozen=True)
class WarpPoint:
    """A source sample position mapped to a target sample position."""

    source_sample: int
    target_sample: int
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_sample": int(self.source_sample),
            "target_sample": int(self.target_sample),
            "confidence": float(self.confidence),
        }


def _coerce_point(point: WarpPoint | Mapping[str, Any]) -> WarpPoint:
    if isinstance(point, WarpPoint):
        return point
    if isinstance(point, Mapping):
        return WarpPoint(
            round(float(point["source_sample"])),
            round(float(point["target_sample"])),
            float(point.get("confidence", 1.0)),
        )
    raise TypeError("warp points must be WarpPoint instances or mappings")


def _validated_ratio_bounds(min_ratio: float, max_ratio: float) -> tuple[float, float]:
    lo = float(min_ratio)
    hi = float(max_ratio)
    if not (math.isfinite(lo) and math.isfinite(hi)) or lo <= 0.0 or hi < lo:
        raise ValueError("stretch ratio bounds must satisfy 0 < min_ratio <= max_ratio")
    return lo, hi


def validate_warp_points(
    points: Sequence[WarpPoint | Mapping[str, Any]],
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
) -> list[WarpPoint]:
    """Validate monotonic warp points and local stretch ratios."""
    lo, hi = _validated_ratio_bounds(min_ratio, max_ratio)
    items = [_coerce_point(p) for p in points]
    if len(items) < 2:
        raise ValueError("at least 2 warp points are required")
    for point in items:
        if not (
            math.isfinite(float(point.source_sample))
            and math.isfinite(float(point.target_sample))
            and math.isfinite(float(point.confidence))
        ):
            raise ValueError("warp point values must be finite")
    for prev, cur in itertools.pairwise(items):
        dx = float(cur.source_sample) - float(prev.source_sample)
        dy = float(cur.target_sample) - float(prev.target_sample)
        if dx <= 0.0 or dy <= 0.0:
            raise ValueError("warp points must be strictly monotonic in source and target")
        ratio = dy / dx
        if ratio < lo - 1e-9 or ratio > hi + 1e-9:
            raise ValueError(f"local stretch ratio {ratio:.6f} is outside [{lo:.6f}, {hi:.6f}]")
    return items


def local_stretch_ratios(
    points: Sequence[WarpPoint | Mapping[str, Any]],
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
) -> list[float]:
    """Return target/source duration ratio for each consecutive point segment."""
    _validated_ratio_bounds(min_ratio, max_ratio)
    items = [_coerce_point(p) for p in points]
    if len(items) < 2:
        raise ValueError("at least 2 warp points are required")
    ratios: list[float] = []
    for a, b in itertools.pairwise(items):
        dx = float(b.source_sample) - float(a.source_sample)
        dy = float(b.target_sample) - float(a.target_sample)
        if not (math.isfinite(dx) and math.isfinite(dy)) or dx <= 0.0 or dy <= 0.0:
            raise ValueError("warp points must be strictly monotonic in source and target")
        ratios.append(dy / dx)
    return ratios


def map_source_to_target(
    source_samples: np.ndarray | Sequence[float] | float,
    points: Sequence[WarpPoint | Mapping[str, Any]],
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
) -> np.ndarray:
    """Linearly interpolate (and extrapolate) source samples onto target samples."""
    items = validate_warp_points(points, min_ratio=min_ratio, max_ratio=max_ratio)
    src = np.array([float(p.source_sample) for p in items], dtype=np.float64)
    tgt = np.array([float(p.target_sample) for p in items], dtype=np.float64)

    def _map(values: Any) -> np.ndarray:
        arr = np.asarray(values, dtype=np.float64)
        mapped = np.interp(arr, src, tgt)
        left = arr < src[0]
        right = arr > src[-1]
        left_slope = (tgt[1] - tgt[0]) / (src[1] - src[0])
        right_slope = (tgt[-1] - tgt[-2]) / (src[-1] - src[-2])
        if np.any(left):
            mapped[left] = tgt[0] + (arr[left] - src[0]) * left_slope
        if np.any(right):
            mapped[right] = tgt[-1] + (arr[right] - src[-1]) * right_slope
        return mapped

    if np.ndim(source_samples) == 0:
        return _map(source_samples)  # type: ignore[return-value]
    return _map(source_samples)


def build_time_map(
    points: Sequence[WarpPoint | Mapping[str, Any]],
    source_samples: np.ndarray | Sequence[float] | float,
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
) -> np.ndarray:
    """Build a linear time map from warp points evaluated at ``source_samples``."""
    return map_source_to_target(source_samples, points, min_ratio=min_ratio, max_ratio=max_ratio)


def optimize_warp_targets(
    source: np.ndarray | Sequence[float],
    desired: np.ndarray | Sequence[float],
    weights: np.ndarray | Sequence[float],
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
    smoothness: float = 0.1,
    pinned_endpoints: bool = False,
) -> np.ndarray:
    """Find feasible target samples minimizing weighted deviation and ratio roughness.

    Constraints keep every segment ratio in ``[min_ratio, max_ratio]``. With
    ``pinned_endpoints`` the first and last targets are held at the desired
    endpoints, which keeps the output duration fixed.
    """
    from scipy.optimize import Bounds, LinearConstraint, minimize

    lo, hi = _validated_ratio_bounds(min_ratio, max_ratio)
    if not math.isfinite(float(smoothness)) or float(smoothness) < 0.0:
        raise ValueError("smoothness must be finite and non-negative")
    src = np.asarray(source, dtype=np.float64).reshape(-1)
    des = np.asarray(desired, dtype=np.float64).reshape(-1)
    w = np.asarray(weights, dtype=np.float64).reshape(-1)
    n = int(src.size)
    if n < 2:
        raise ValueError("at least 2 warp targets are required")
    if des.size != n or w.size != n:
        raise ValueError("source, desired and weights must have the same length")
    if not (np.all(np.isfinite(src)) and np.all(np.isfinite(des)) and np.all(np.isfinite(w))):
        raise ValueError("source, desired and weights must be finite")
    if np.any(w < 0.0):
        raise ValueError("weights must be non-negative")
    dx = np.diff(src)
    if np.any(dx <= 0.0):
        raise ValueError("source must be strictly increasing")

    smooth = float(smoothness)
    lb = lo * dx
    ub = hi * dx

    if pinned_endpoints:
        total = float(des[-1] - des[0])
        span = float(src[-1] - src[0])
        lo_total = lo * span
        hi_total = hi * span
        if total < lo_total - 1e-7 or total > hi_total + 1e-7:
            raise ValueError("pinned endpoints are incompatible with stretch ratio bounds")
        if hi > lo:
            t = float(np.clip((total - lo_total) / ((hi - lo) * span), 0.0, 1.0))
        else:
            t = 0.0
        ratios = lo + t * (hi - lo)
        x0 = np.concatenate(([float(des[0])], float(des[0]) + np.cumsum(ratios * dx)))
        bounds = Bounds(
            np.r_[des[0], np.full(n - 2, -np.inf), des[-1]],
            np.r_[des[0], np.full(n - 2, np.inf), des[-1]],
        )
    else:
        increments = np.clip(np.diff(des), lb, ub)
        x0 = np.concatenate(([float(des[0])], float(des[0]) + np.cumsum(increments)))
        bounds = Bounds(np.full(n, -np.inf), np.full(n, np.inf))

    def objective(x: np.ndarray) -> float:
        dev = x - des
        value = float(np.sum(w * dev * dev))
        if smooth > 0.0 and n > 2:
            ratios = np.diff(x) / dx
            delta = np.diff(ratios)
            value += smooth * float(np.sum(delta * delta))
        return value

    def gradient(x: np.ndarray) -> np.ndarray:
        grad = 2.0 * w * (x - des)
        if smooth > 0.0 and n > 2:
            ratios = np.diff(x) / dx
            delta = np.diff(ratios)
            d_penalty_dr = np.zeros(n - 1, dtype=np.float64)
            d_penalty_dr[:-1] -= 2.0 * smooth * delta
            d_penalty_dr[1:] += 2.0 * smooth * delta
            contrib = d_penalty_dr / dx
            grad[:-1] -= contrib
            grad[1:] += contrib
        return grad

    matrix = np.zeros((n - 1, n), dtype=np.float64)
    for i in range(n - 1):
        matrix[i, i] = -1.0
        matrix[i, i + 1] = 1.0
    constraint = LinearConstraint(matrix, lb, ub)
    result = minimize(
        objective,
        x0,
        jac=gradient,
        method="SLSQP",
        bounds=bounds,
        constraints=[constraint],
        options={"maxiter": 300, "ftol": 1e-10, "disp": False},
    )
    targets = np.asarray(result.x, dtype=np.float64)
    increments = np.diff(targets)
    feasible = (
        targets.size == n
        and np.all(np.isfinite(targets))
        and bool(np.all(increments >= lb - 1e-6))
        and bool(np.all(increments <= ub + 1e-6))
    )
    if pinned_endpoints and feasible:
        feasible = abs(targets[0] - des[0]) <= 1e-5 and abs(targets[-1] - des[-1]) <= 1e-5
    if not feasible:
        raise RuntimeError(f"warp target optimization failed: {result.message}")
    return targets


def _round_targets_to_integers(
    source_int: np.ndarray,
    targets: np.ndarray,
    min_ratio: float,
    max_ratio: float,
    pinned_endpoints: bool,
) -> np.ndarray:
    """Round optimized targets to integers while keeping segment ratios in bounds."""
    n = int(source_int.size)
    if n == 2:
        return np.array(
            [int(source_int[0]), max(int(source_int[0]) + 1, round(targets[-1]))],
            dtype=np.int64,
        )
    dx = np.diff(source_int).astype(np.float64)
    d_float = np.diff(targets)
    lo_i = np.ceil(min_ratio * dx - 1e-9).astype(np.int64)
    hi_i = np.floor(max_ratio * dx + 1e-9).astype(np.int64)
    lo_i = np.maximum(lo_i, 1)
    hi_i = np.maximum(hi_i, lo_i)
    base = np.floor(d_float + 1e-9).astype(np.int64)
    base = np.clip(base, lo_i, hi_i)
    start = round(targets[0])
    if pinned_endpoints:
        total_delta = round(targets[-1]) - start
    else:
        total_delta = round(float(np.sum(d_float)))
    total_delta = max(total_delta, int(np.sum(lo_i)))
    total_delta = min(total_delta, int(np.sum(hi_i)))
    remaining = total_delta - int(np.sum(base))
    frac = d_float - np.floor(d_float + 1e-9)
    order = sorted(range(n - 1), key=lambda i: (-frac[i], i))
    while remaining > 0:
        changed = False
        for i in order:
            if remaining <= 0:
                break
            if base[i] < hi_i[i]:
                base[i] += 1
                remaining -= 1
                changed = True
        if not changed:
            break
    while remaining < 0:
        changed = False
        for i in reversed(order):
            if remaining >= 0:
                break
            if base[i] > lo_i[i]:
                base[i] -= 1
                remaining += 1
                changed = True
        if not changed:
            break
    result = np.empty(n, dtype=np.int64)
    result[0] = start
    result[1:] = start + np.cumsum(base)
    if pinned_endpoints:
        result[-1] = round(targets[-1])
    return result


def _fit_length(data: np.ndarray, length: int) -> np.ndarray:
    if length <= 0:
        return np.zeros((data.shape[0], 0), dtype=np.float32)
    if data.shape[1] == length:
        return data.astype(np.float32, copy=False)
    if data.shape[1] > length:
        return data[:, :length].astype(np.float32, copy=False)
    pad = np.zeros((data.shape[0], length - data.shape[1]), dtype=np.float32)
    return np.concatenate([data.astype(np.float32, copy=False), pad], axis=1)


def _scipy_stretch(data: np.ndarray, target_length: int) -> np.ndarray:
    from scipy.signal import resample

    if data.shape[1] == 0 or target_length <= 0:
        return np.zeros((data.shape[0], max(0, target_length)), dtype=np.float32)
    if data.shape[1] == 1:
        return np.repeat(data[:, :1], target_length, axis=1).astype(np.float32)
    out = resample(data.astype(np.float64), num=target_length, axis=1)
    return np.asarray(out, dtype=np.float32)


def _backend_stretch(
    data: np.ndarray,
    sr: int,
    target_length: int,
    backend: Any,
) -> np.ndarray:
    import tempfile

    import soundfile as sf

    ratio = target_length / float(data.shape[1])
    with tempfile.TemporaryDirectory(prefix="tk-warp-") as tmp:
        src_path = Path(tmp) / "source.wav"
        dst_path = Path(tmp) / "dest.wav"
        sf.write(str(src_path), data.T.astype(np.float32), sr, subtype="FLOAT")
        result_path = Path(backend.stretch(src_path, dst_path, ratio))
        if not result_path.exists():
            result_path = dst_path
        out, _ = sf.read(str(result_path), dtype="float32", always_2d=True)
    arr = np.ascontiguousarray(out.T)
    if arr.shape[0] != data.shape[0]:
        raise ValueError("backend changed channel count during stretch")
    return _fit_length(arr, target_length)


def _stretch_array(
    data: np.ndarray,
    sr: int,
    target_length: int,
    *,
    preserve_pitch: bool,
    backend: Any | None = None,
) -> np.ndarray:
    data = np.asarray(data, dtype=np.float32)
    channels, source_length = data.shape
    if target_length <= 0:
        return np.zeros((channels, 0), dtype=np.float32)
    if source_length <= 0:
        return np.zeros((channels, target_length), dtype=np.float32)
    if target_length == source_length:
        return data.copy()
    if float(np.max(np.abs(data))) <= 1e-8:
        return np.zeros((channels, target_length), dtype=np.float32)
    if not preserve_pitch:
        return _scipy_stretch(data, target_length)
    if backend is not None and backend.available():
        return _backend_stretch(data, sr, target_length, backend)
    if source_length < 64:
        return _scipy_stretch(data, target_length)

    import librosa

    n_fft = min(2048, 1 << max(6, math.floor(math.log2(source_length))))
    rate = source_length / float(target_length)
    out = np.empty((channels, target_length), dtype=np.float32)
    for channel in range(channels):
        with warnings.catch_warnings():
            # librosa's numba phase-vocoder emits a benign cast warning on some inputs.
            warnings.filterwarnings(
                "ignore",
                message="invalid value encountered in cast",
                category=RuntimeWarning,
            )
            stretched = librosa.effects.time_stretch(
                data[channel].astype(np.float32),
                rate=float(rate),
                n_fft=n_fft,
            )
        out[channel] = _fit_length(
            np.asarray(stretched, dtype=np.float32).reshape(1, -1), target_length
        )[0]
    return out


def apply_global_stretch(
    audio: AudioBuffer,
    ratio: float,
    preserve_pitch: bool = True,
    *,
    backend: Any | None = None,
) -> AudioBuffer:
    """Scale duration by ``ratio`` (new duration / old duration).

    Pitch is preserved with a phase vocoder (or a supplied backend); with
    ``preserve_pitch=False`` plain resampling changes duration and pitch.
    """
    if not math.isfinite(float(ratio)) or float(ratio) <= 0.0:
        raise ValueError("ratio must be positive and finite")
    ratio = float(ratio)
    if audio.frames == 0 or abs(ratio - 1.0) < 1e-4:
        return audio.copy()
    target_length = max(1, round(audio.frames * ratio))
    if target_length == audio.frames:
        return audio.copy()
    if float(np.max(np.abs(audio.data))) <= 1e-8:
        return AudioBuffer(
            np.zeros((audio.channels, target_length), dtype=np.float32), audio.sample_rate
        )
    out = _stretch_array(
        audio.data,
        audio.sample_rate,
        target_length,
        preserve_pitch=preserve_pitch,
        backend=backend,
    )
    return AudioBuffer(out, audio.sample_rate)


def apply_warp(
    audio: AudioBuffer,
    points: Sequence[WarpPoint | Mapping[str, Any]],
    preserve_pitch: bool = True,
    *,
    crossfade_ms: float = 5.0,
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
    backend: Any | None = None,
) -> AudioBuffer:
    """Apply a piecewise linear source->target time map to audio.

    Consecutive warped segments are overlap-added with short crossfades to
    avoid boundary clicks. Output duration follows the warp target timeline.
    """
    if crossfade_ms < 0.0:
        raise ValueError("crossfade_ms must be non-negative")
    items = validate_warp_points(points, min_ratio=min_ratio, max_ratio=max_ratio)
    frames = audio.frames
    if frames == 0:
        return audio.copy()
    sr = audio.sample_rate
    src_points = np.array([float(p.source_sample) for p in items], dtype=np.float64)
    tgt_points = np.array([float(p.target_sample) for p in items], dtype=np.float64)
    if np.allclose(src_points, tgt_points, atol=1e-6):
        return audio.copy()

    def _interp_extrap(values: np.ndarray, xp: np.ndarray, fp: np.ndarray) -> np.ndarray:
        arr = np.asarray(values, dtype=np.float64)
        result = np.interp(arr, xp, fp)
        left = arr < xp[0]
        right = arr > xp[-1]
        left_slope = (fp[1] - fp[0]) / (xp[1] - xp[0])
        right_slope = (fp[-1] - fp[-2]) / (xp[-1] - xp[-2])
        if np.any(left):
            result[left] = fp[0] + (arr[left] - xp[0]) * left_slope
        if np.any(right):
            result[right] = fp[-1] + (arr[right] - xp[-1]) * right_slope
        return result

    def _map(values: np.ndarray) -> np.ndarray:
        return _interp_extrap(values, src_points, tgt_points)

    def _inverse(values: np.ndarray) -> np.ndarray:
        return _interp_extrap(values, tgt_points, src_points)

    src_breaks = [0.0, float(frames)]
    for p in items:
        if 0.0 < float(p.source_sample) < float(frames):
            src_breaks.append(float(p.source_sample))
    src_breaks_arr = np.array(sorted(set(src_breaks)), dtype=np.float64)
    tgt_breaks = _map(src_breaks_arr)
    if np.any(np.diff(tgt_breaks) <= 0.0):
        raise ValueError("warp map must increase target samples across the audio")
    out_frames = max(1, round(float(tgt_breaks[-1])))
    out = np.zeros((audio.channels, out_frames), dtype=np.float32)
    if float(np.max(np.abs(audio.data))) <= 1e-8:
        return AudioBuffer(out, sr)

    num_segments = int(src_breaks_arr.size - 1)
    requested_xf = round(float(crossfade_ms) * sr / 1000.0)
    xf = min(requested_xf, max(0, out_frames // 4))
    if num_segments <= 1:
        xf = 0
    half = xf / 2.0
    fade_len = xf

    for i in range(num_segments):
        s0 = float(src_breaks_arr[i])
        s1 = float(src_breaks_arr[i + 1])
        t0 = float(tgt_breaks[i])
        t1 = float(tgt_breaks[i + 1])
        ext_t0 = t0 - half if i > 0 else t0
        ext_t1 = t1 + half if i + 1 < num_segments else t1
        ext_s0 = float(_inverse(np.array([ext_t0]))[0]) if i > 0 else s0
        ext_s1 = float(_inverse(np.array([ext_t1]))[0]) if i + 1 < num_segments else s1
        ext_s0 = max(0.0, min(float(frames), ext_s0))
        ext_s1 = max(0.0, min(float(frames), ext_s1))
        start_sample = round(ext_s0)
        end_sample = round(ext_s1)
        out_start = max(0, round(ext_t0))
        out_end = min(out_frames, round(ext_t1))
        if out_end <= out_start or end_sample <= start_sample:
            continue
        target_len = out_end - out_start
        segment = _stretch_array(
            audio.data[:, start_sample:end_sample],
            sr,
            target_len,
            preserve_pitch=preserve_pitch,
            backend=backend,
        )
        if fade_len > 0:
            fl = min(fade_len, target_len)
            if i > 0:
                ramp = np.linspace(0.0, 1.0, fl, dtype=np.float32)
                segment[:, :fl] *= ramp[np.newaxis, :]
            if i + 1 < num_segments:
                ramp = np.linspace(1.0, 0.0, fl, dtype=np.float32)
                segment[:, target_len - fl :] *= ramp[np.newaxis, :]
        out[:, out_start:out_end] += segment
    return AudioBuffer(out, sr)


__all__ = [
    "WarpPoint",
    "apply_global_stretch",
    "apply_warp",
    "build_time_map",
    "local_stretch_ratios",
    "map_source_to_target",
    "optimize_warp_targets",
    "validate_warp_points",
]
