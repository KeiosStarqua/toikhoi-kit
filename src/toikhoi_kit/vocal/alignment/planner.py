"""Deterministic, validated alignment plans for standalone audio and Ardour tracks."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from ...core import AudioBuffer
from .anchors import extract_vocal_anchors
from .config import AlignmentConfig
from .correction import apply_correction_plan, calculate_global_shift
from .drift import estimate_timing_from_targets
from .grid import grid_step_seconds, grid_times, validate_bpm
from .matching import GridPoint, match_anchors_to_grid
from .strategy import calculate_timing_metrics, select_strategy

PLAN_SCHEMA_VERSION = "1.0"
STRATEGIES = {
    "NOOP",
    "SHIFT_REGION",
    "GLOBAL_STRETCH",
    "LOCAL_WARP",
    "COMPOSITE",
    "MANUAL_REVIEW",
}
OPERATION_KINDS = {
    "NOOP",
    "SHIFT_REGION",
    "SHIFT_PHRASE",
    "GLOBAL_STRETCH",
    "LOCAL_WARP",
    "MANUAL_REVIEW",
}
_MODE_STRATEGY = {
    "adaptive": None,
    "shift": "SHIFT_REGION",
    "stretch": "GLOBAL_STRETCH",
    "local": "LOCAL_WARP",
    "none": "NOOP",
}


def config_from_options(
    *,
    preset: str | None = None,
    strength: float | None = None,
    subdivision: int | None = None,
    preserve_pitch: bool | None = None,
    config: AlignmentConfig | None = None,
) -> AlignmentConfig:
    """Build an AlignmentConfig from preset + explicit overrides."""
    cfg = config or AlignmentConfig()
    if preset:
        cfg = AlignmentConfig.from_preset(preset)
    changes: dict[str, Any] = {}
    if strength is not None:
        changes["strength"] = float(strength)
    if subdivision is not None:
        changes["subdivision"] = int(subdivision)
    if preserve_pitch is not None:
        changes["preserve_pitch"] = bool(preserve_pitch)
    return replace(cfg, **changes) if changes else cfg


def analyze_wav_alignment(
    source: str | Path | AudioBuffer,
    bpm: float,
    *,
    config: AlignmentConfig | None = None,
    sr: int = 24000,
    hop_length: int = 120,
    onset_threshold: float = 0.12,
) -> dict[str, Any]:
    """Analyze standalone audio against a fixed grid anchored at t=0."""
    cfg = config or AlignmentConfig()
    bpm_value = validate_bpm(bpm)
    if sr <= 0 or hop_length <= 0:
        raise ValueError("sr and hop_length must be positive")
    if isinstance(source, AudioBuffer):
        buffer = source
        fingerprint = "sha256:" + hashlib.sha256(buffer.data.tobytes()).hexdigest()
        source_path = None
    else:
        path = Path(source)
        buffer = AudioBuffer.load(path)
        fingerprint = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        source_path = str(path)
    duration = float(buffer.duration)
    step = grid_step_seconds(bpm_value, cfg.subdivision)
    region = {
        "id": "audio",
        "name": Path(source_path).name if source_path else "audio",
        "source_paths": [source_path] if source_path else [],
        "position_sec": 0.0,
        "source_start_sec": 0.0,
        "duration_sec": duration,
        "sample_rate": buffer.sample_rate,
        "channels": buffer.channels,
        "muted": False,
        "locked": False,
        "playback_start": None,
        "length_stretch": 1.0,
    }
    anchors = extract_vocal_anchors(
        buffer,
        cfg,
        sr=sr,
        hop_length=hop_length,
        onset_threshold=onset_threshold,
    )
    times = grid_times(bpm_value, cfg.subdivision, 0.0, duration + step)
    grid = [
        GridPoint(
            index=index,
            time_sec=float(time),
            sample=round(float(time) * buffer.sample_rate),
            bar=int(index // (subdivision_steps(cfg.subdivision) * 4)) + 1,
            beat=(
                (index % (subdivision_steps(cfg.subdivision) * 4))
                // subdivision_steps(cfg.subdivision)
                + 1
            ),
            subdivision=cfg.subdivision,
            strength=1.0,
            is_downbeat=index % (subdivision_steps(cfg.subdivision) * 4) == 0,
        )
        for index, time in enumerate(times)
    ]
    matches = match_anchors_to_grid(
        anchors,
        grid,
        max_shift_sec=cfg.max_shift_ms / 1000.0,
    )
    warnings: list[str] = []
    ambiguous = False
    if not anchors:
        warnings.append("no vocal anchors detected")
    elif len(anchors) < cfg.min_anchor_count:
        warnings.append(f"few anchors detected ({len(anchors)} < {cfg.min_anchor_count})")
    if anchors and not matches:
        warnings.append("no anchors matched to the grid within max_shift_ms")
    if len(matches) >= 3:
        near_edge = [
            match
            for match in matches
            if abs(abs(match.error_ms) / 1000.0 - step / 2.0) <= step * 0.1
        ]
        if len(near_edge) / len(matches) >= 0.35:
            ambiguous = True
            warnings.append("many anchors sit near half a grid step; subdivision may alias")

    timing = None
    if matches:
        timing = estimate_timing_from_targets(
            [match.original_time_sec for match in matches],
            [match.target_time_sec for match in matches],
            confidence=[match.confidence for match in matches],
            seed=cfg.seed,
        )
        drift = timing.drift
        diagnosis = drift.diagnosis
        flags = drift.flags
        metrics = calculate_timing_metrics([match.error_ms for match in matches])
        outliers = set(drift.outlier_indices)
        match_dicts = []
        for index, match in enumerate(matches):
            data = match.to_dict()
            data["inlier"] = index not in outliers
            match_dicts.append(data)
        inlier_ratio = float(drift.inlier_ratio)
    else:
        drift = None
        diagnosis = "insufficient_data"
        flags = []
        metrics = {
            "median_signed_ms": 0.0,
            "median_absolute_ms": 0.0,
            "p95_absolute_ms": 0.0,
            "mad_ms": 0.0,
        }
        match_dicts = []
        inlier_ratio = 0.0
    mean_conf = float(np.mean([a.confidence for a in anchors])) if anchors else 0.0
    residual_ms = float(drift.residual_median_ms) if drift is not None else 0.0
    timing_quality = inlier_ratio * float(np.exp(-residual_ms / 100.0))
    confidence = float(np.clip(0.5 * mean_conf + 0.5 * timing_quality, 0.0, 1.0))
    if not matches:
        confidence = float(np.clip(mean_conf * 0.5, 0.0, 1.0))
    report: dict[str, Any] = {
        "session": {
            "name": "audio",
            "file": source_path,
            "session_dir": None,
            "sample_rate": buffer.sample_rate,
            "fingerprint": fingerprint,
        },
        "track": "audio",
        "mode": "vocal-to-grid",
        "grid": {
            "bpm": bpm_value,
            "time_signature": "4/4",
            "subdivision": cfg.subdivision,
            "grid_step_seconds": step,
            "origin_seconds": 0.0,
            "grid_points": len(grid),
            "tempo_segments": [
                {
                    "start_beat": 0.0,
                    "start_sec": 0.0,
                    "bpm": bpm_value,
                    "end_beat": None,
                }
            ],
            "meters": [{"start_beat": 0.0, "start_sec": 0.0, "beats_per_bar": 4, "note_value": 4}],
            "first_grid_seconds": grid[0].time_sec if grid else None,
            "last_grid_seconds": grid[-1].time_sec if grid else None,
        },
        "regions": [region],
        "duration": round(duration, 6),
        "anchors": [anchor.to_dict() for anchor in anchors],
        "anchor_count": len(anchors),
        "matches": match_dicts,
        "timing": {
            "metrics": metrics,
            "drift": drift.to_dict() if drift is not None else None,
            "inlier_ratio": inlier_ratio,
        },
        "diagnosis": diagnosis,
        "flags": flags,
        "confidence": round(confidence, 4),
        "phase_ambiguous": ambiguous,
        "warnings": warnings,
        "config": cfg.to_dict(),
    }
    report["strategy"] = select_strategy(report, cfg)
    return report


def subdivision_steps(subdivision: int) -> int:
    """Grid steps per beat for a note-value subdivision."""
    return int(subdivision) // 4


def _plan_id(analysis: dict[str, Any], strategy: str, cfg: AlignmentConfig) -> str:
    payload = {
        "session": analysis.get("session", {}).get("fingerprint"),
        "track": analysis.get("track"),
        "strategy": strategy,
        "config": cfg.to_dict(),
        "matches": [
            (m.get("anchor_id"), m.get("target_time_sec")) for m in analysis.get("matches", [])
        ],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return f"alignment-{digest[:12]}"


def _active_regions(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    regions = analysis.get("regions") or []
    active = [region for region in regions if not region.get("muted", False)]
    return active or list(regions)


def _build_operations(
    analysis: dict[str, Any],
    strategy: str,
    cfg: AlignmentConfig,
) -> tuple[list[dict[str, Any]], list[str]]:
    regions = _active_regions(analysis)
    matches = analysis.get("matches") or []
    drift = (analysis.get("timing") or {}).get("drift") or {}
    warnings: list[str] = []
    operations: list[dict[str, Any]] = []
    if strategy in {"NOOP", "MANUAL_REVIEW"}:
        return operations, warnings
    if any(region.get("locked") for region in regions):
        warnings.append("locked region cannot be modified; manual review required")
        return [], warnings
    confidence = float(analysis.get("confidence", 0.0))
    for region in regions:
        region_id = str(region.get("id", ""))
        start = float(region.get("position_sec", 0.0))
        end = start + float(region.get("duration_sec", 0.0))
        region_matches = [
            match
            for match in matches
            if start - 1e-6 <= float(match.get("original_time_sec", 0.0)) <= end + 1e-6
        ]
        if strategy == "SHIFT_REGION":
            shift = calculate_global_shift(
                matches,
                strength=cfg.strength,
                max_shift_ms=cfg.max_shift_ms,
            )
            earliest = min(
                (float(region.get("position_sec", 0.0)) for region in regions),
                default=0.0,
            )
            is_daw = bool((analysis.get("session") or {}).get("session_dir"))
            if is_daw:
                bounded = max(shift, -earliest) if earliest > 0 else max(shift, 0.0)
            else:
                bounded = shift
            if abs(bounded - shift) > 1e-9:
                warnings.append("global shift clamped to keep regions at or after timeline zero")
                shift = bounded
            if abs(shift) < 1e-9:
                continue
            operations.append(
                {
                    "operation_id": f"op-{len(operations) + 1:03d}",
                    "region_id": region_id,
                    "kind": "SHIFT_REGION",
                    "start_sec": start,
                    "end_sec": end,
                    "shift_sec": shift,
                    "shift_seconds": shift,
                    "stretch_ratio": 1.0,
                    "warp_points": (),
                    "confidence": confidence,
                    "reason": "global offset correction",
                }
            )
        elif strategy in {"GLOBAL_STRETCH", "COMPOSITE"}:
            time_scale = float(drift.get("time_scale", 1.0))
            grid_offset = float(drift.get("grid_offset_seconds", 0.0))
            operations.append(
                {
                    "operation_id": f"op-{len(operations) + 1:03d}",
                    "region_id": region_id,
                    "kind": "GLOBAL_STRETCH",
                    "start_sec": start,
                    "end_sec": end,
                    "shift_sec": grid_offset,
                    "stretch_ratio": time_scale,
                    "strength": cfg.strength,
                    "preserve_pitch": cfg.preserve_pitch,
                    "min_stretch_ratio": cfg.min_stretch_ratio,
                    "max_stretch_ratio": cfg.max_stretch_ratio,
                    "confidence": confidence,
                    "reason": (
                        "composite global shift + tempo stretch"
                        if strategy == "COMPOSITE"
                        else "tempo drift correction"
                    ),
                }
            )
        elif strategy == "LOCAL_WARP":
            if not region_matches:
                continue
            original_times = [float(match["original_time_sec"]) - start for match in region_matches]
            target_times = [float(match["target_time_sec"]) - start for match in region_matches]
            operation: dict[str, Any] = {
                "operation_id": f"op-{len(operations) + 1:03d}",
                "region_id": region_id,
                "kind": "LOCAL_WARP",
                "start_sec": start,
                "end_sec": end,
                "shift_sec": 0.0,
                "stretch_ratio": 1.0,
                "original_times": original_times,
                "target_times": target_times,
                "match_confidence": [
                    float(match.get("confidence", 1.0)) for match in region_matches
                ],
                "strength": cfg.strength,
                "deadband_ms": cfg.timing_deadband_ms,
                "max_local_shift_ms": cfg.max_local_shift_ms,
                "min_ratio": cfg.min_stretch_ratio,
                "max_ratio": cfg.max_stretch_ratio,
                "preserve_pitch": cfg.preserve_pitch,
                "min_distance_sec": cfg.min_anchor_distance_ms / 1000.0,
                "confidence": confidence,
                "reason": "local timing correction",
            }
            operations.append(operation)
    if not operations and strategy not in {"NOOP", "MANUAL_REVIEW"}:
        warnings.append("no applicable operations for this strategy")
    return operations, warnings


def create_alignment_plan(
    analysis: dict[str, Any],
    *,
    config: AlignmentConfig | None = None,
    mode: str = "adaptive",
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Create a deterministic, immutable JSON alignment plan from an analysis report."""
    cfg = config or AlignmentConfig()
    mode_key = str(mode).strip().lower()
    if mode_key not in _MODE_STRATEGY:
        raise ValueError(
            f"unknown mode {mode!r}; expected one of {', '.join(sorted(_MODE_STRATEGY))}"
        )
    metrics = (analysis.get("timing") or {}).get("metrics") or {}
    confidence = float(analysis.get("confidence", 0.0))
    anchor_count = int(analysis.get("anchor_count", len(analysis.get("anchors") or [])))
    phase_ambiguous = bool(analysis.get("phase_ambiguous", False))
    strategy_input = {
        "confidence": confidence,
        "anchor_count": anchor_count,
        "phase_ambiguous": phase_ambiguous,
        "diagnosis": analysis.get("diagnosis"),
        "matches": analysis.get("matches") or [],
    }
    strategy = select_strategy(strategy_input, cfg)
    override = _MODE_STRATEGY[mode_key]
    if override is not None and strategy != "MANUAL_REVIEW":
        strategy = override
    warnings = list(analysis.get("warnings") or [])
    if strategy == "MANUAL_REVIEW" and not warnings:
        warnings.append("alignment confidence or evidence is insufficient; manual review required")
    operations, op_warnings = _build_operations(analysis, strategy, cfg)
    warnings.extend(op_warnings)
    if (
        strategy in {"SHIFT_REGION", "GLOBAL_STRETCH", "LOCAL_WARP", "COMPOSITE"}
        and not operations
        and not any("locked" in warning for warning in op_warnings)
    ):
        strategy = "NOOP"
    requires_review = strategy == "MANUAL_REVIEW" or any(
        "locked" in warning for warning in op_warnings
    )
    if requires_review:
        strategy = "MANUAL_REVIEW"
        operations = []
    session_info = analysis.get("session") or {}
    plan: dict[str, Any] = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "plan_id": plan_id or _plan_id(analysis, strategy, cfg),
        "session": {
            "name": session_info.get("name"),
            "file": session_info.get("file"),
            "fingerprint": session_info.get("fingerprint"),
            "sample_rate": session_info.get("sample_rate"),
        },
        "track": analysis.get("track"),
        "mode": analysis.get("mode", "vocal-to-grid"),
        "strategy": strategy,
        "confidence": round(confidence, 4),
        "diagnosis": analysis.get("diagnosis"),
        "flags": list(analysis.get("flags") or []),
        "before": {
            "median_absolute_ms": metrics.get("median_absolute_ms"),
            "p95_absolute_ms": metrics.get("p95_absolute_ms"),
            "median_signed_ms": metrics.get("median_signed_ms"),
            "mad_ms": metrics.get("mad_ms"),
        },
        "operations": operations,
        "safety": {
            "preserve_original": True,
            "backup_required": True,
            "requires_manual_review": bool(requires_review),
        },
        "config": cfg.to_dict(),
        "warnings": warnings,
    }
    validate_plan(plan)
    return plan


def validate_plan(plan: dict[str, Any]) -> None:
    """Validate the plan contract; raise ValueError on malformed or unsafe plans."""
    if not isinstance(plan, dict):
        raise TypeError("plan must be a JSON object")
    if plan.get("schema_version") != PLAN_SCHEMA_VERSION:
        raise ValueError(f"unsupported plan schema_version: {plan.get('schema_version')!r}")
    strategy = plan.get("strategy")
    if strategy not in STRATEGIES:
        raise ValueError(f"invalid plan strategy: {strategy!r}")
    session = plan.get("session")
    if not isinstance(session, dict) or not session.get("fingerprint"):
        raise ValueError("plan is missing session.fingerprint")
    safety = plan.get("safety")
    if not isinstance(safety, dict):
        raise TypeError("plan is missing safety block")
    if safety.get("preserve_original") is not True:
        raise ValueError("plan must preserve original audio")
    if strategy == "MANUAL_REVIEW" and plan.get("operations"):
        raise ValueError("MANUAL_REVIEW plans must not contain operations")
    if safety.get("requires_manual_review") and plan.get("operations"):
        raise ValueError("manual-review plans must not contain operations")
    operations = plan.get("operations")
    if not isinstance(operations, list):
        raise TypeError("plan.operations must be a list")
    seen_ids: set[str] = set()
    for operation in operations:
        if not isinstance(operation, dict):
            raise TypeError("each operation must be an object")
        kind = operation.get("kind")
        if kind not in OPERATION_KINDS:
            raise ValueError(f"invalid operation kind: {kind!r}")
        if kind == "MANUAL_REVIEW":
            raise ValueError("MANUAL_REVIEW operation cannot be applied automatically")
        region_id = operation.get("region_id")
        if not region_id:
            raise ValueError("operation is missing region_id")
        if kind in {"SHIFT_REGION", "GLOBAL_STRETCH", "LOCAL_WARP"}:
            op_id = operation.get("operation_id")
            if not op_id:
                raise ValueError("operation is missing operation_id")
            if op_id in seen_ids:
                raise ValueError(f"duplicate operation_id: {op_id}")
            seen_ids.add(op_id)
            for key in ("start_sec", "end_sec"):
                value = operation.get(key)
                if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                    raise ValueError(f"operation {op_id} has invalid {key}")
            if float(operation["end_sec"]) < float(operation["start_sec"]):
                raise ValueError(f"operation {op_id} ends before it starts")
        if kind == "SHIFT_REGION":
            shift = operation.get("shift_sec")
            if not isinstance(shift, (int, float)) or not math.isfinite(float(shift)):
                raise ValueError("SHIFT_REGION requires finite shift_sec")
        if kind == "GLOBAL_STRETCH":
            ratio = operation.get("stretch_ratio")
            if not isinstance(ratio, (int, float)) or not math.isfinite(float(ratio)) or ratio <= 0:
                raise ValueError("GLOBAL_STRETCH requires positive stretch_ratio")
        if kind == "LOCAL_WARP":
            has_points = "warp_points" in operation
            has_arrays = "original_times" in operation and "target_times" in operation
            if not (has_points or has_arrays):
                raise ValueError("LOCAL_WARP requires warp_points or original_times/target_times")
            if has_arrays:
                src = operation["original_times"]
                tgt = operation["target_times"]
                if len(src) != len(tgt):
                    raise ValueError("LOCAL_WARP original_times and target_times length mismatch")
    if strategy in {"SHIFT_REGION", "GLOBAL_STRETCH", "LOCAL_WARP", "COMPOSITE"} and not operations:
        raise ValueError(f"{strategy} plan requires at least one operation")


def save_plan(plan: dict[str, Any], path: str | Path) -> Path:
    """Validate and write a plan JSON file."""
    validate_plan(plan)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return target


def load_plan(path: str | Path) -> dict[str, Any]:
    """Read and validate a plan JSON file."""
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read alignment plan {source}: {exc}") from exc
    validate_plan(data)
    return data


def _shift_buffer(audio: AudioBuffer, shift_sec: float) -> AudioBuffer:
    """Bake a timeline shift into standalone audio (positive = later)."""
    shift_samples = round(float(shift_sec) * audio.sample_rate)
    if shift_samples == 0:
        return audio.copy()
    if shift_samples > 0:
        out = np.zeros((audio.channels, audio.frames + shift_samples), dtype=np.float32)
        out[:, shift_samples:] = audio.data
        return AudioBuffer(out, audio.sample_rate)
    cut = min(audio.frames, -shift_samples)
    return AudioBuffer(audio.data[:, cut:].copy(), audio.sample_rate)


def apply_plan_to_audio(
    audio: AudioBuffer,
    plan: dict[str, Any],
    *,
    region_id: str = "audio",
    preserve_pitch: bool | None = None,
) -> tuple[AudioBuffer, dict[str, Any]]:
    """Apply plan operations that target one audio buffer (standalone WAV flow)."""
    validate_plan(plan)
    if plan["safety"].get("requires_manual_review"):
        raise ValueError("plan requires manual review and cannot be applied automatically")
    operations = [op for op in plan["operations"] if op.get("region_id") == region_id]
    if not operations:
        return audio.copy(), {"applied": False, "reason": "no operations for region"}
    current = audio.copy()
    metadata: list[dict[str, Any]] = []
    for operation in operations:
        op_for_audio = dict(operation)
        if preserve_pitch is not None:
            op_for_audio["preserve_pitch"] = preserve_pitch
        if operation["kind"] == "LOCAL_WARP":
            op_for_audio["confidence"] = operation.get(
                "match_confidence", operation.get("confidence", 1.0)
            )
        corrected, meta = apply_correction_plan(current, op_for_audio)
        metadata.append(meta)
        current = corrected
        applied_shift = float(meta.get("applied_shift_sec", 0.0) or 0.0)
        if applied_shift:
            current = _shift_buffer(current, applied_shift)
            meta["shift_baked"] = True
    return current, {"applied": True, "operations": metadata}


__all__ = [
    "OPERATION_KINDS",
    "PLAN_SCHEMA_VERSION",
    "STRATEGIES",
    "analyze_wav_alignment",
    "apply_plan_to_audio",
    "config_from_options",
    "create_alignment_plan",
    "load_plan",
    "save_plan",
    "validate_plan",
]
