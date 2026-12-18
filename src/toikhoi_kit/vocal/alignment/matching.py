"""Monotonic anchor-to-grid matching with skip penalties and banded DP."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class GridPoint:
    """One grid point compatible with an Ardour-style beat grid."""

    index: int
    time_sec: float
    sample: int = 0
    bar: int = 0
    beat: int = 0
    subdivision: int = 16
    strength: float = 1.0
    is_downbeat: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": int(self.index),
            "time_sec": round(float(self.time_sec), 6),
            "sample": int(self.sample),
            "bar": int(self.bar),
            "beat": int(self.beat),
            "subdivision": int(self.subdivision),
            "strength": round(float(self.strength), 4),
            "is_downbeat": bool(self.is_downbeat),
        }


@dataclass(frozen=True)
class AlignmentMatch:
    """An anchor matched to a grid point."""

    anchor_id: str
    grid_index: int
    original_time_sec: float
    target_time_sec: float
    error_ms: float
    confidence: float
    cost: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "anchor_id": self.anchor_id,
            "grid_index": int(self.grid_index),
            "original_time_sec": round(float(self.original_time_sec), 6),
            "target_time_sec": round(float(self.target_time_sec), 6),
            "error_ms": round(float(self.error_ms), 3),
            "confidence": round(float(self.confidence), 4),
            "cost": round(float(self.cost), 4),
        }


def _anchor_time(anchor: Any) -> float:
    if isinstance(anchor, Mapping):
        for key in ("timeline_time_sec", "source_time_sec", "time_sec", "time"):
            if key in anchor and anchor[key] is not None:
                return float(anchor[key])
    for key in ("timeline_time_sec", "source_time_sec", "time_sec", "time"):
        value = getattr(anchor, key, None)
        if value is not None:
            return float(value)
    raise ValueError("anchor has no time attribute")


def _anchor_confidence(anchor: Any) -> float:
    if isinstance(anchor, Mapping):
        return float(anchor.get("confidence", 1.0))
    return float(getattr(anchor, "confidence", 1.0))


def _anchor_importance(anchor: Any) -> float:
    if isinstance(anchor, Mapping):
        return float(anchor.get("importance", 1.0))
    return float(getattr(anchor, "importance", 1.0))


def _grid_time(grid_point: Any) -> float:
    if isinstance(grid_point, Mapping):
        return float(grid_point["time_sec"])
    return float(grid_point.time_sec)


def _grid_strength(grid_point: Any) -> float:
    if isinstance(grid_point, Mapping):
        return float(grid_point.get("strength", 1.0))
    return float(getattr(grid_point, "strength", 1.0))


def _anchor_id(anchor: Any, index: int) -> str:
    if isinstance(anchor, Mapping):
        value = anchor.get("id", f"anchor-{index}")
    else:
        value = getattr(anchor, "id", f"anchor-{index}")
    return str(value)


def matching_cost(anchor: Any, grid_point: Any, sigma_sec: float = 0.05) -> float:
    """Quadratic timing error plus confidence and importance/strength mismatch."""
    sigma = float(sigma_sec)
    if not math.isfinite(sigma) or sigma <= 0.0:
        raise ValueError("sigma_sec must be positive")
    error = _anchor_time(anchor) - _grid_time(grid_point)
    confidence = _anchor_confidence(anchor)
    importance = _anchor_importance(anchor)
    strength = _grid_strength(grid_point)
    return (error / sigma) ** 2 + 0.5 * (1.0 - confidence) + 0.3 * abs(importance - strength)


def _better(
    value: float,
    state: tuple[int, int] | None,
    old_value: float,
    old_state: tuple[int, int] | None,
) -> bool:
    if value < old_value - 1e-12:
        return True
    if abs(value - old_value) <= 1e-12:
        new_key = (-1, -1) if state is None else state
        old_key = (-1, -1) if old_state is None else old_state
        return new_key < old_key
    return False


def match_anchors_to_grid(
    anchors: Sequence[Any],
    grid: Sequence[Any],
    max_shift_sec: float = 0.15,
    skip_anchor_penalty: float = 2.0,
    skip_grid_penalty: float = 0.05,
    band: float | None = None,
    *,
    sigma_sec: float = 0.05,
) -> list[AlignmentMatch]:
    """Globally optimal monotonic matching of anchors to grid points.

    Protected anchors are never matched (treated as skipped). Candidate grid
    points are limited to the ``max_shift_sec`` time window and optional
    ``band`` (integer grid-point radius, or float time half-window in seconds).
    """
    if not math.isfinite(max_shift_sec) or max_shift_sec < 0.0:
        raise ValueError("max_shift_sec must be non-negative")
    if not math.isfinite(skip_anchor_penalty) or skip_anchor_penalty < 0.0:
        raise ValueError("skip_anchor_penalty must be non-negative")
    if not math.isfinite(skip_grid_penalty) or skip_grid_penalty < 0.0:
        raise ValueError("skip_grid_penalty must be non-negative")
    if band is not None:
        if isinstance(band, bool) or not isinstance(band, (int, float)):
            raise ValueError("band must be a non-negative number or None")
        if not math.isfinite(float(band)) or float(band) < 0.0:
            raise ValueError("band must be non-negative")
    if not math.isfinite(sigma_sec) or sigma_sec <= 0.0:
        raise ValueError("sigma_sec must be positive")

    anchor_list = list(anchors)
    grid_points = list(grid)
    if not anchor_list or not grid_points:
        return []
    if any(
        _grid_time(grid_points[k]) > _grid_time(grid_points[k + 1])
        for k in range(len(grid_points) - 1)
    ):
        grid_points.sort(
            key=lambda gp: (
                _grid_time(gp),
                int(gp.get("index", 0) if isinstance(gp, Mapping) else getattr(gp, "index", 0)),
            )
        )
    grid_times = np.array([_grid_time(gp) for gp in grid_points], dtype=np.float64)
    n = len(anchor_list)
    m = len(grid_points)

    skip_anchor = np.array(
        [skip_anchor_penalty * _anchor_confidence(anchor) for anchor in anchor_list],
        dtype=np.float64,
    )
    prefix_skip_anchor = np.zeros(n + 1, dtype=np.float64)
    prefix_skip_anchor[1:] = np.cumsum(skip_anchor)

    candidates_by_anchor: list[list[tuple[int, float]]] = []
    all_candidate_indices: set[int] = set()
    for anchor in anchor_list:
        protected = (
            bool(anchor.get("protected", False))
            if isinstance(anchor, Mapping)
            else bool(getattr(anchor, "protected", False))
        )
        if protected:
            candidates_by_anchor.append([])
            continue
        try:
            t = _anchor_time(anchor)
        except ValueError:
            candidates_by_anchor.append([])
            continue
        if not math.isfinite(t):
            candidates_by_anchor.append([])
            continue
        time_window = max_shift_sec
        lo = int(np.searchsorted(grid_times, t - time_window, side="left"))
        hi = int(np.searchsorted(grid_times, t + time_window, side="right"))
        if hi <= lo:
            candidates_by_anchor.append([])
            continue
        if band is not None:
            if isinstance(band, float):
                half = min(time_window, float(band))
                lo = int(np.searchsorted(grid_times, t - half, side="left"))
                hi = int(np.searchsorted(grid_times, t + half, side="right"))
                if hi <= lo:
                    candidates_by_anchor.append([])
                    continue
            else:
                radius = int(band)
                local = np.abs(grid_times[lo:hi] - t)
                center = lo + int(np.argmin(local))
                lo = max(lo, center - radius)
                hi = min(hi, center + radius + 1)
        candidates: list[tuple[int, float]] = []
        for j in range(lo, hi):
            error = t - float(grid_times[j])
            if abs(error) > max_shift_sec + 1e-12:
                continue
            cost = matching_cost(anchor, grid_points[j], sigma_sec=sigma_sec)
            candidates.append((j, cost))
            all_candidate_indices.add(j)
        candidates_by_anchor.append(candidates)

    if not all_candidate_indices:
        return []

    unique_js = sorted(all_candidate_indices)
    pos_of = {j: pos + 1 for pos, j in enumerate(unique_js)}
    q = len(unique_js)
    inf = float("inf")
    fenwick_value = [inf] * (q + 1)
    fenwick_state: list[tuple[int, int] | None] = [None] * (q + 1)

    def update(pos: int, value: float, state: tuple[int, int]) -> None:
        k = pos
        while k <= q:
            if _better(value, state, fenwick_value[k], fenwick_state[k]):
                fenwick_value[k] = value
                fenwick_state[k] = state
            k += k & -k

    def query(pos: int) -> tuple[float, tuple[int, int] | None]:
        best_value = inf
        best_state: tuple[int, int] | None = None
        k = pos
        while k > 0:
            if _better(fenwick_value[k], fenwick_state[k], best_value, best_state):
                best_value = fenwick_value[k]
                best_state = fenwick_state[k]
            k -= k & -k
        return best_value, best_state

    dp: dict[tuple[int, int], float] = {}
    prev: dict[tuple[int, int], tuple[int, int] | None] = {}
    cost_at: dict[tuple[int, int], float] = {}

    for i, candidates in enumerate(candidates_by_anchor):
        if not candidates:
            continue
        states_i: list[tuple[int, float]] = []
        for j, cost in candidates:
            pos = pos_of[j]
            prev_value, prev_state = query(pos - 1)
            if _better(0.0, None, prev_value, prev_state):
                best_value: float = 0.0
                best_state: tuple[int, int] | None = None
            else:
                best_value = prev_value
                best_state = prev_state
            value = cost + prefix_skip_anchor[i] + skip_grid_penalty * j + best_value
            key = (i, j)
            dp[key] = value
            prev[key] = best_state
            cost_at[key] = cost
            states_i.append((j, value))
        next_prefix = prefix_skip_anchor[i + 1]
        for j, value in states_i:
            update(
                pos_of[j],
                value - next_prefix - skip_grid_penalty * (j + 1),
                (i, j),
            )

    best_total = prefix_skip_anchor[n] + skip_grid_penalty * m
    best_last: tuple[int, int] | None = None
    for (i, j), value in dp.items():
        total = (
            value
            + (prefix_skip_anchor[n] - prefix_skip_anchor[i + 1])
            + skip_grid_penalty * (m - j - 1)
        )
        if total < best_total - 1e-12:
            best_total = total
            best_last = (i, j)

    if best_last is None:
        return []
    chain: list[tuple[int, int]] = []
    current: tuple[int, int] | None = best_last
    while current is not None:
        chain.append(current)
        current = prev[current]
    chain.reverse()

    matches: list[AlignmentMatch] = []
    for i, j in chain:
        anchor = anchor_list[i]
        grid_point = grid_points[j]
        original_time = _anchor_time(anchor)
        target_time = _grid_time(grid_point)
        grid_index_raw = (
            grid_point.get("index", j)
            if isinstance(grid_point, Mapping)
            else getattr(grid_point, "index", j)
        )
        matches.append(
            AlignmentMatch(
                anchor_id=_anchor_id(anchor, i),
                grid_index=int(grid_index_raw),
                original_time_sec=original_time,
                target_time_sec=target_time,
                error_ms=(original_time - target_time) * 1000.0,
                confidence=_anchor_confidence(anchor),
                cost=float(cost_at[(i, j)]),
            )
        )
    return matches


def evaluate_timing(matches: Sequence[Any]) -> dict[str, float | int]:
    """Summarize absolute/signed timing errors of matched anchors."""
    errors: list[float] = []
    for match in matches:
        if isinstance(match, Mapping):
            value = match.get("error_ms")
        else:
            value = getattr(match, "error_ms", None)
        if value is not None:
            errors.append(float(value))
    if not errors:
        return {
            "count": 0,
            "mean_signed_ms": 0.0,
            "mean_absolute_ms": 0.0,
            "median_signed_ms": 0.0,
            "median_absolute_ms": 0.0,
            "p95_absolute_ms": 0.0,
            "max_absolute_ms": 0.0,
        }
    arr = np.asarray(errors, dtype=np.float64)
    abs_err = np.abs(arr)
    return {
        "count": int(arr.size),
        "mean_signed_ms": float(np.mean(arr)),
        "mean_absolute_ms": float(np.mean(abs_err)),
        "median_signed_ms": float(np.median(arr)),
        "median_absolute_ms": float(np.median(abs_err)),
        "p95_absolute_ms": float(np.percentile(abs_err, 95)),
        "max_absolute_ms": float(np.max(abs_err)),
    }


__all__ = [
    "AlignmentMatch",
    "GridPoint",
    "evaluate_timing",
    "match_anchors_to_grid",
    "matching_cost",
]
