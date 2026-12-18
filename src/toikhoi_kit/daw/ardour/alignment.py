"""DAW-aware vocal alignment analysis against the real Ardour beat grid."""

from __future__ import annotations

from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np

from ...vocal.alignment.anchors import VocalAnchor, extract_vocal_anchors
from ...vocal.alignment.config import AlignmentConfig
from ...vocal.alignment.downbeat import fit_grid_to_vocal
from ...vocal.alignment.drift import estimate_timing_from_targets
from ...vocal.alignment.grid import grid_step_seconds
from ...vocal.alignment.matching import evaluate_timing, match_anchors_to_grid
from ...vocal.alignment.strategy import calculate_timing_metrics, select_strategy
from .audio_sources import (
    TimelineRegion,
    render_track_analysis_buffer,
    resolve_track_regions,
    source_to_timeline_time,
    timeline_to_source_time,
)
from .session import ArdourSession
from .tempo_map import (
    TempoMap,
    generate_session_grid,
    read_meter_map,
    read_tempo_map,
)


def _as_session(session_or_path: ArdourSession | str | Path) -> ArdourSession:
    if isinstance(session_or_path, ArdourSession):
        return session_or_path
    return ArdourSession(session_or_path)


def _session_fingerprint(session: ArdourSession) -> str:
    try:
        from .alignment_writer import fingerprint_session
    except ImportError:  # pragma: no cover - fallback before writer module import
        import hashlib

        return "sha256:" + hashlib.sha256(session.file.read_bytes()).hexdigest()
    try:
        return fingerprint_session(session)
    except Exception:  # noqa: BLE001  # pragma: no cover - defensive
        import hashlib

        return "sha256:" + hashlib.sha256(session.file.read_bytes()).hexdigest()


def _region_dict(region: TimelineRegion) -> dict[str, Any]:
    data = asdict(region)
    data["source_paths"] = list(region.source_paths)
    return data


def _tempo_map_dict(tempo_map: TempoMap) -> dict[str, Any]:
    return {
        "segments": [asdict(segment) for segment in tempo_map.segments],
        "meters": [asdict(meter) for meter in tempo_map.meters],
        "bpm": tempo_map.segments[0].bpm,
        "time_signature": tempo_map.meters[0].time_signature if tempo_map.meters else "4/4",
        "origin_seconds": tempo_map.segments[0].start_sec,
    }


def _grid_anchor_warnings(
    anchors: list[VocalAnchor],
    config: AlignmentConfig,
    matches: list[Any],
    step: float,
) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    if not anchors:
        warnings.append("no vocal anchors detected")
    elif len(anchors) < config.min_anchor_count:
        warnings.append(
            f"few anchors detected ({len(anchors)} < {config.min_anchor_count}); "
            "alignment confidence is low"
        )
    if anchors and not matches:
        warnings.append("no anchors matched to the DAW grid within max_shift_ms")
    ambiguous = False
    if step > 0.0 and len(matches) >= 3:
        near_edge = [m for m in matches if abs(abs(m.error_ms) / 1000.0 - step / 2.0) <= step * 0.1]
        if len(near_edge) / len(matches) >= 0.35:
            ambiguous = True
            warnings.append(
                "many anchors sit near half a grid step; subdivision may be too coarse "
                "or drift is aliasing the match"
            )
    return ambiguous, warnings


def analyze_track_alignment(
    session: ArdourSession | str | Path,
    track_name: str,
    *,
    subdivision: int | None = None,
    config: AlignmentConfig | None = None,
    sr: int = 24000,
    hop_length: int = 120,
    onset_threshold: float = 0.12,
    inlier_tolerance_sec: float = 0.035,
    global_offset_threshold_sec: float = 0.02,
    drift_threshold_sec: float = 0.025,
    local_p95_threshold_sec: float = 0.04,
) -> dict[str, Any]:
    """Analyze a track's vocal anchors against the fixed Ardour session grid.

    Source/timeline coordinates are resolved through the actual region positions
    and source offsets; the grid comes from the session tempo/meter map, never
    from a freshly estimated BPM.
    """
    sess = _as_session(session)
    cfg = config or AlignmentConfig()
    if subdivision is not None:
        cfg = replace(cfg, subdivision=int(subdivision))
    if sr <= 0 or hop_length <= 0:
        raise ValueError("sr and hop_length must be positive")
    all_regions = resolve_track_regions(sess, track_name)
    regions = [region for region in all_regions if not region.muted]
    if not regions:
        raise ValueError(f"track {track_name!r} has no unmuted audio regions")
    tempo_map = read_tempo_map(sess)
    buffer = render_track_analysis_buffer(sess, track_name)
    duration = float(buffer.duration)
    if duration <= 0.0:
        raise ValueError(f"track {track_name!r} rendered to empty audio")

    anchors = extract_vocal_anchors(
        buffer,
        cfg,
        sr=sr,
        hop_length=hop_length,
        onset_threshold=onset_threshold,
    )
    grid_start = max(0.0, min(region.position_sec for region in regions) - 0.5)
    grid_end = max(region.position_sec + region.duration_sec for region in regions) + 0.5
    grid = generate_session_grid(sess, grid_start, grid_end, cfg.subdivision)
    matches = match_anchors_to_grid(
        anchors,
        grid,
        max_shift_sec=cfg.max_shift_ms / 1000.0,
    )

    bpm = float(tempo_map.segments[0].bpm)
    step = grid_step_seconds(bpm, cfg.subdivision)
    if len(grid) >= 2:
        step = float(grid[1].time_sec - grid[0].time_sec)

    warnings: list[str] = []
    ambiguous, warning_text = _grid_anchor_warnings(anchors, cfg, matches, step)
    warnings.extend(warning_text)

    timing_analysis = None
    if matches:
        timing_analysis = estimate_timing_from_targets(
            [match.original_time_sec for match in matches],
            [match.target_time_sec for match in matches],
            confidence=[match.confidence for match in matches],
            seed=cfg.seed,
            inlier_tolerance_sec=inlier_tolerance_sec,
            global_offset_threshold_sec=global_offset_threshold_sec,
            drift_threshold_sec=drift_threshold_sec,
            local_p95_threshold_sec=local_p95_threshold_sec,
        )
        drift = timing_analysis.drift
        diagnosis = drift.diagnosis
        flags = drift.flags
        metrics = calculate_timing_metrics([match.error_ms for match in matches])
        outlier_ids = set(drift.outlier_indices)
        match_dicts = []
        for index, match in enumerate(matches):
            data = match.to_dict()
            data["inlier"] = index not in outlier_ids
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

    mean_confidence = float(np.mean([anchor.confidence for anchor in anchors])) if anchors else 0.0
    residual_ms = float(drift.residual_median_ms) if drift is not None else 0.0
    timing_quality = inlier_ratio * float(np.exp(-residual_ms / 100.0))
    confidence = float(np.clip(0.5 * mean_confidence + 0.5 * timing_quality, 0.0, 1.0))
    if not matches:
        confidence = float(np.clip(mean_confidence * 0.5, 0.0, 1.0))
    report: dict[str, Any] = {
        "session": {
            "name": sess.name,
            "file": str(sess.file),
            "session_dir": str(sess.session_dir),
            "sample_rate": sess.sample_rate,
            "fingerprint": _session_fingerprint(sess),
        },
        "track": track_name,
        "mode": "vocal-to-grid",
        "grid": {
            "bpm": bpm,
            "time_signature": tempo_map.time_signature_at_beat(0.0),
            "subdivision": cfg.subdivision,
            "grid_step_seconds": step,
            "origin_seconds": tempo_map.segments[0].start_sec,
            "grid_points": len(grid),
            "tempo_segments": [asdict(segment) for segment in tempo_map.segments],
            "meters": [asdict(meter) for meter in tempo_map.meters],
            "first_grid_seconds": grid[0].time_sec if grid else None,
            "last_grid_seconds": grid[-1].time_sec if grid else None,
        },
        "regions": [_region_dict(region) for region in all_regions],
        "duration": round(duration, 6),
        "anchors": [anchor.to_dict() for anchor in anchors],
        "anchor_count": len(anchors),
        "matches": match_dicts,
        "timing": {
            "metrics": metrics,
            "drift": drift.to_dict() if drift is not None else None,
            "evaluation": evaluate_timing(matches),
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


def inspect_grid(
    session: ArdourSession | str | Path,
    *,
    subdivision: int = 16,
    start_sec: float | None = None,
    end_sec: float | None = None,
    preview_points: int = 16,
) -> dict[str, Any]:
    """Read the actual Ardour tempo/meter map and preview its session grid."""
    sess = _as_session(session)
    tempo_map = read_tempo_map(sess)
    meters = read_meter_map(sess)
    if start_sec is None:
        start_sec = 0.0
    if end_sec is None:
        regions = [r for r in sess.regions() if r.kind == "audio"]
        region_end = max(
            (region.position_seconds + region.length_seconds for region in regions),
            default=0.0,
        )
        range_ends = [
            location.end_seconds for location in sess.locations() if location.is_session_range
        ]
        end_sec = max(region_end, max(range_ends, default=0.0), float(start_sec) + 1.0)
    grid = generate_session_grid(sess, float(start_sec), float(end_sec), subdivision)
    step = float(grid[1].time_sec - grid[0].time_sec) if len(grid) >= 2 else None
    return {
        "session": {
            "name": sess.name,
            "file": str(sess.file),
            "sample_rate": sess.sample_rate,
        },
        "bpm": tempo_map.segments[0].bpm,
        "time_signature": meters[0].time_signature if meters else "4/4",
        "subdivision": subdivision,
        "grid_step_seconds": step,
        "origin_seconds": tempo_map.segments[0].start_sec,
        "tempo_segments": [asdict(segment) for segment in tempo_map.segments],
        "meters": [asdict(meter) for meter in meters],
        "start_sec": float(start_sec),
        "end_sec": float(end_sec),
        "grid_points": len(grid),
        "grid_preview": [asdict(point) for point in grid[: max(0, preview_points)]],
    }


def fit_track_grid(
    session: ArdourSession | str | Path,
    track_name: str,
    *,
    bpm: float | None = None,
    meter: int = 4,
    config: AlignmentConfig | None = None,
) -> dict[str, Any]:
    """Grid-to-Vocal: suggest tempo/downbeat candidates from a track's vocal."""
    sess = _as_session(session)
    cfg = config or AlignmentConfig()
    buffer = render_track_analysis_buffer(sess, track_name)
    regions = resolve_track_regions(sess, track_name)
    result = fit_grid_to_vocal(
        buffer,
        bpm=bpm,
        meter=meter,
        config=cfg,
    )
    result["track"] = track_name
    result["mode"] = "grid-to-vocal"
    result["session"] = {
        "name": sess.name,
        "file": str(sess.file),
        "sample_rate": sess.sample_rate,
        "fingerprint": _session_fingerprint(sess),
    }
    result["regions"] = [_region_dict(region) for region in regions]
    return result


def region_source_to_timeline(
    session: ArdourSession | str | Path, track_name: str, region_id: str, source_sec: float
) -> float:
    """Map a source-file timestamp to session timeline time for a region."""
    regions = resolve_track_regions(session, track_name)
    for region in regions:
        if region.id == str(region_id) or region.name == region_id:
            return source_to_timeline_time(region, source_sec)
    raise KeyError(f"region not found on track {track_name!r}: {region_id!r}")


def timeline_to_region_source(
    session: ArdourSession | str | Path, track_name: str, region_id: str, timeline_sec: float
) -> float:
    """Map a session timeline timestamp back to source-file time for a region."""
    regions = resolve_track_regions(session, track_name)
    for region in regions:
        if region.id == str(region_id) or region.name == region_id:
            return timeline_to_source_time(region, timeline_sec)
    raise KeyError(f"region not found on track {track_name!r}: {region_id!r}")


def _resolve_region(sess: ArdourSession, track_name: str, region_id: str) -> TimelineRegion:
    for region in resolve_track_regions(sess, track_name):
        if region.id == str(region_id):
            return region
    raise ValueError(f"region {region_id!r} is not on track {track_name!r}")


def apply_track_alignment(
    session: ArdourSession | str | Path,
    track_name: str,
    plan: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Validate and apply a plan to an Ardour session transactionally.

    SHIFT_REGION moves the region position only; GLOBAL_STRETCH and LOCAL_WARP
    render corrected audio via the SDK correction engine into a new source file
    and rewrite only the target region. Originals are never overwritten.
    """
    from ...vocal.alignment.correction import apply_correction_plan
    from ...vocal.alignment.planner import validate_plan
    from ...vocal.alignment.quality import validate_corrected_audio
    from .alignment_writer import validate_session_references
    from .audio_sources import read_region_audio
    from .transaction import (
        check_session_fingerprint,
        commit_alignment_transaction,
        stage_alignment_operations,
    )

    sess = _as_session(session)
    validate_plan(plan)
    plan_track = plan.get("track")
    if plan_track not in (None, track_name):
        raise ValueError(f"plan is for track {plan_track!r}, not {track_name!r}")
    if plan.get("strategy") == "MANUAL_REVIEW" or plan.get("safety", {}).get(
        "requires_manual_review"
    ):
        raise ValueError("plan requires manual review and cannot be applied automatically")
    expected_fp = plan.get("session", {}).get("fingerprint")
    if not expected_fp:
        raise ValueError("plan is missing the session fingerprint")
    check_session_fingerprint(sess, expected_fp)
    operations = plan.get("operations", [])
    regions = {region.id: region for region in resolve_track_regions(sess, track_name)}
    active_regions = {rid: region for rid, region in regions.items() if not region.muted}
    for operation in operations:
        kind = operation.get("kind")
        if kind in {"NOOP"}:
            continue
        region_id = str(operation.get("region_id"))
        if region_id not in active_regions:
            raise ValueError(
                f"region {region_id!r} is not an unmuted region on track {track_name!r}"
            )
        if active_regions[region_id].locked:
            raise ValueError(f"region {region_id!r} is locked and cannot be modified")
    if dry_run:
        return {
            "valid": True,
            "dry_run": True,
            "plan_id": plan.get("plan_id"),
            "strategy": plan.get("strategy"),
            "track": track_name,
            "session_file": str(sess.file),
            "backup_required": True,
            "operations": operations,
            "unit_hint": "no changes were written",
        }

    cfg = plan.get("config") or {}
    region_audio_cache: dict[str, Any] = {}

    def _original_audio(region_id: str) -> Any:
        if region_id not in region_audio_cache:
            region_audio_cache[region_id] = read_region_audio(sess, region_id)
        return region_audio_cache[region_id]

    def _audio_provider(operation: dict[str, Any]) -> Any:
        kind = operation.get("kind")
        region_id = str(operation["region_id"])
        region = active_regions[region_id]
        original = _original_audio(region_id)
        op = dict(operation)
        op.setdefault("preserve_pitch", bool(cfg.get("preserve_pitch", True)))
        if kind == "GLOBAL_STRETCH":
            op.setdefault("time_scale", op.get("stretch_ratio", 1.0))
            op.setdefault("strength", cfg.get("strength", 0.65))
            op.setdefault("min_stretch_ratio", cfg.get("min_stretch_ratio", 0.90))
            op.setdefault("max_stretch_ratio", cfg.get("max_stretch_ratio", 1.10))
            corrected, meta = apply_correction_plan(original, op)
            shift = float(meta.get("applied_shift_sec", 0.0) or 0.0)
            new_position = region.position_sec + shift
            if new_position < -1e-9:
                raise ValueError(f"correction would move region {region_id!r} before timeline zero")
            operation["position_seconds"] = max(0.0, new_position)
            operation["length_seconds"] = corrected.duration
            operation["source_start_seconds"] = 0.0
            operation["applied_shift_sec"] = shift
            operation["applied_scale"] = float(meta.get("applied_scale", 1.0))
            operation["stretch_ratio_applied"] = (
                corrected.frames / float(original.frames) if original.frames else 1.0
            )
            stretch_check = validate_corrected_audio(
                original,
                corrected,
                boundaries=(),
                expected_samples=corrected.frames,
                max_pitch_cents=10.0,
                min_stretch_ratio=float(cfg.get("min_stretch_ratio", 0.90)),
                max_stretch_ratio=float(cfg.get("max_stretch_ratio", 1.10)),
                duration_tolerance_samples=0,
            )
            if not stretch_check["passed"]:
                raise ValueError(
                    f"audio QC failed for region {region_id!r}: {stretch_check['metrics']}"
                )
            operation["qc_pitch_cents"] = stretch_check["metrics"].get("pitch_median_cents")
            return corrected
        if kind == "LOCAL_WARP":
            op["confidence"] = op.get("match_confidence", op.get("confidence", 1.0))
            corrected, meta = apply_correction_plan(original, op)
            operation["position_seconds"] = region.position_sec
            operation["length_seconds"] = corrected.duration
            operation["source_start_seconds"] = 0.0
            operation["applied_shift_sec"] = 0.0
            operation["local_ratios"] = list(meta.get("local_ratios", []))
            local_check = validate_corrected_audio(
                original,
                corrected,
                boundaries=(),
                expected_samples=original.frames,
                duration_tolerance_samples=0,
                max_pitch_cents=10.0,
                min_stretch_ratio=float(cfg.get("min_stretch_ratio", 0.90)),
                max_stretch_ratio=float(cfg.get("max_stretch_ratio", 1.10)),
            )
            if not local_check["passed"]:
                raise ValueError(
                    f"audio QC failed for region {region_id!r}: {local_check['metrics']}"
                )
            operation["qc_pitch_cents"] = local_check["metrics"].get("pitch_median_cents")
            return corrected
        raise ValueError(f"cannot render audio for operation kind {kind!r}")

    transaction = stage_alignment_operations(sess, plan, audio_provider=_audio_provider)
    result = commit_alignment_transaction(transaction)
    if not result.get("success"):
        raise ValueError(
            f"alignment commit failed: {result.get('error')} "
            f"(rolled_back={result.get('rolled_back')})"
        )
    issues = validate_session_references(ArdourSession(sess.file))
    if issues:
        raise ValueError(f"session reference validation failed after apply: {issues[:3]}")
    result.update(
        {
            "plan_id": plan.get("plan_id"),
            "strategy": plan.get("strategy"),
            "track": track_name,
            "backup_required": True,
        }
    )
    return result


def _unrelated_region_changes(
    sess: ArdourSession, track_name: str, backup_session_file: Path
) -> int:
    try:
        from .audio_sources import _iter_playlist_regions

        old_regions = {
            (track, region.get("id")): dict(region.attrib)
            for track, region in _iter_playlist_regions(ArdourSession(backup_session_file))
            if track != track_name
        }
        new_regions = {
            (track, region.get("id")): dict(region.attrib)
            for track, region in _iter_playlist_regions(sess)
            if track != track_name
        }
        changed = 0
        for key in set(old_regions) | set(new_regions):
            if old_regions.get(key) != new_regions.get(key):
                changed += 1
        return changed
    except Exception:  # noqa: BLE001 - best-effort integrity signal
        return 0


def check_track_alignment(
    session: ArdourSession | str | Path,
    track_name: str,
    *,
    subdivision: int = 16,
    config: AlignmentConfig | None = None,
    max_median_ms: float = 25.0,
    max_p95_ms: float = 60.0,
    max_pitch_cents: float = 10.0,
    min_stretch_ratio: float = 0.90,
    max_stretch_ratio: float = 1.10,
    max_boundary_clicks: int = 0,
) -> dict[str, Any]:
    """Run timing and audio QC on a track after alignment."""
    from ...vocal.alignment.quality import check_clipping, detect_boundary_clicks
    from .alignment_writer import validate_session_references
    from .audio_sources import read_region_audio
    from .transaction import alignment_root, latest_backup

    sess = _as_session(session)
    report = analyze_track_alignment(sess, track_name, subdivision=subdivision, config=config)
    metrics = report["timing"]["metrics"]
    median_ms = float(metrics.get("median_absolute_ms", 0.0))
    p95_ms = float(metrics.get("p95_absolute_ms", 0.0))
    regions = [region for region in resolve_track_regions(sess, track_name) if not region.muted]
    clipping = 0
    boundary_clicks: list[int] = []
    for region in regions:
        audio = read_region_audio(sess, region.id)
        clipping += int(check_clipping(audio))
        boundaries = [1, audio.frames - 1] if audio.frames > 2 else []
        if boundaries:
            clicks = detect_boundary_clicks(audio, boundaries)
            boundary_clicks.extend(int(click) for click in clicks)

    # Latest committed transaction for this session (QC metadata + stretch ratios).
    latest_ops: list[dict[str, Any]] = []
    tx_root = alignment_root(sess) / "transactions"
    if tx_root.is_dir():
        import json

        rx = []
        for child in tx_root.iterdir():
            manifest = child / "manifest.json"
            if not child.is_dir() or not manifest.is_file():
                continue
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("status") == "committed":
                rx.append((str(data.get("transaction_id")), data))
        if rx:
            rx.sort(key=lambda item: item[0])
            latest_ops = list(rx[-1][1].get("operations", []))

    pitch_values = [
        abs(float(op["qc_pitch_cents"]))
        for op in latest_ops
        if op.get("qc_pitch_cents") is not None
    ]
    pitch_median = float(np.median(pitch_values)) if pitch_values else None
    stretch_ratios: list[float] = []
    for op in latest_ops:
        ratios = op.get("local_ratios") or []
        stretch_ratios.extend(float(value) for value in ratios if value is not None)
        if op.get("stretch_ratio_applied") is not None:
            stretch_ratios.append(float(op["stretch_ratio_applied"]))
    ratio_ok = all(
        min_stretch_ratio - 1e-6 <= value <= max_stretch_ratio + 1e-6 for value in stretch_ratios
    )

    issues: list[dict[str, Any]] = []
    if median_ms > max_median_ms:
        issues.append(
            {
                "code": "TIMING_MEDIAN",
                "severity": "error",
                "message": f"median onset error {median_ms:.2f} ms > {max_median_ms:.2f} ms",
            }
        )
    if p95_ms > max_p95_ms:
        issues.append(
            {
                "code": "TIMING_P95",
                "severity": "error",
                "message": f"p95 onset error {p95_ms:.2f} ms > {max_p95_ms:.2f} ms",
            }
        )
    if clipping > 0:
        issues.append(
            {
                "code": "CLIPPING",
                "severity": "error",
                "message": f"{clipping} clipped samples found",
            }
        )
    if len(boundary_clicks) > max_boundary_clicks:
        issues.append(
            {
                "code": "BOUNDARY_CLICK",
                "severity": "error",
                "message": f"{len(boundary_clicks)} boundary click candidate(s) found",
            }
        )
    if pitch_median is not None and pitch_median > max_pitch_cents:
        issues.append(
            {
                "code": "PITCH_DEVIATION",
                "severity": "error",
                "message": f"median pitch deviation {pitch_median:.2f} cents > {max_pitch_cents:.2f}",
            }
        )
    if not ratio_ok:
        issues.append(
            {
                "code": "STRETCH_RATIO",
                "severity": "error",
                "message": (
                    f"stretch ratio outside [{min_stretch_ratio}, {max_stretch_ratio}]: "
                    f"{stretch_ratios}"
                ),
            }
        )
    reference_issues = validate_session_references(sess)
    if reference_issues:
        issues.append(
            {
                "code": "INVALID_SESSION_REFERENCES",
                "severity": "error",
                "message": f"{len(reference_issues)} invalid session reference(s)",
                "details": reference_issues[:5],
            }
        )
    backup = latest_backup(sess)
    unrelated = 0
    if backup and backup.get("backup_session_file"):
        unrelated = _unrelated_region_changes(
            sess, track_name, Path(str(backup["backup_session_file"]))
        )
    if unrelated:
        issues.append(
            {
                "code": "UNRELATED_TRACK_MODIFIED",
                "severity": "error",
                "message": f"{unrelated} region(s) on other tracks changed",
            }
        )
    warnings: list[str] = []
    if pitch_median is None:
        warnings.append("pitch deviation not checked (no apply QC baseline available)")
    passed = not issues
    return {
        "passed": passed,
        "track": track_name,
        "session": {
            "name": sess.name,
            "file": str(sess.file),
            "fingerprint": _session_fingerprint(sess),
        },
        "strategy": report.get("strategy"),
        "diagnosis": report.get("diagnosis"),
        "confidence": report.get("confidence"),
        "metrics": {
            "median_absolute_ms": median_ms,
            "p95_absolute_ms": p95_ms,
            "median_signed_ms": float(metrics.get("median_signed_ms", 0.0)),
            "mad_ms": float(metrics.get("mad_ms", 0.0)),
            "clipping_samples": clipping,
            "boundary_clicks": boundary_clicks,
            "pitch_deviation_cents": pitch_median,
            "local_stretch_ratios": stretch_ratios,
            "original_source_preserved": not reference_issues,
            "unrelated_tracks_modified": unrelated,
            "invalid_session_references": len(reference_issues),
            "anchor_count": report.get("anchor_count"),
        },
        "thresholds": {
            "max_median_ms": max_median_ms,
            "max_p95_ms": max_p95_ms,
            "max_pitch_cents": max_pitch_cents,
            "min_stretch_ratio": min_stretch_ratio,
            "max_stretch_ratio": max_stretch_ratio,
            "max_boundary_clicks": max_boundary_clicks,
        },
        "issues": issues,
        "warnings": warnings,
        "analysis": {
            "diagnosis": report.get("diagnosis"),
            "flags": report.get("flags"),
            "matches": report.get("matches"),
        },
    }


def run_track_alignment(
    session: ArdourSession | str | Path,
    track_name: str,
    *,
    preset: str | None = None,
    strength: float | None = None,
    subdivision: int | None = None,
    mode: str = "adaptive",
    preserve_pitch: bool | None = None,
    apply: bool = False,
    config: AlignmentConfig | None = None,
    check_thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Unified preview-first workflow; modifies the session only with ``apply=True``."""
    from ...vocal.alignment.planner import (
        config_from_options,
        create_alignment_plan,
    )
    from .transaction import latest_backup, restore_alignment_backup

    sess = _as_session(session)
    cfg = config_from_options(
        preset=preset,
        strength=strength,
        subdivision=subdivision,
        preserve_pitch=preserve_pitch,
        config=config,
    )
    analysis = analyze_track_alignment(sess, track_name, config=cfg)
    plan = create_alignment_plan(analysis, config=cfg, mode=mode)
    result: dict[str, Any] = {
        "applied": False,
        "requires_manual_review": plan["safety"]["requires_manual_review"],
        "strategy": plan["strategy"],
        "track": track_name,
        "analysis": analysis,
        "plan": plan,
    }
    if not apply:
        return result
    if plan["safety"]["requires_manual_review"]:
        return result
    if plan["strategy"] == "NOOP" or not plan["operations"]:
        result["qc"] = check_track_alignment(
            sess,
            track_name,
            subdivision=cfg.subdivision,
            config=cfg,
            **(check_thresholds or {}),
        )
        return result
    applied = apply_track_alignment(sess, track_name, plan)
    result["applied"] = True
    result["apply"] = applied
    fresh = ArdourSession(sess.file)
    qc = check_track_alignment(
        fresh,
        track_name,
        subdivision=cfg.subdivision,
        config=cfg,
        **(check_thresholds or {}),
    )
    result["qc"] = qc
    if not qc["passed"]:
        backup = latest_backup(fresh)
        restore = restore_alignment_backup(fresh, backup_id=backup["backup_id"] if backup else None)
        result["applied"] = False
        result["rolled_back"] = True
        result["restore"] = restore
    return result


__all__ = [
    "analyze_track_alignment",
    "apply_track_alignment",
    "check_track_alignment",
    "fit_track_grid",
    "inspect_grid",
    "region_source_to_timeline",
    "run_track_alignment",
    "timeline_to_region_source",
]
