"""`tk vocal` commands: heuristic vocal analysis and region detection."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import (
    BpmOption,
    ComputeTypeOption,
    DeviceOption,
    ForceOption,
    InputFile,
    JsonFlag,
    KeyOption,
    OptionalOutput,
    OutputFormat,
    WaitFlag,
)
from ..output import CommandResult
from .vocal_lyrics import lyrics_app

vocal_app = typer.Typer(no_args_is_help=True, help="Vocal analysis and region detection.")
detect_app = typer.Typer(no_args_is_help=True, help="Detect vocal regions and pitch contour.")
alignment_app = typer.Typer(
    no_args_is_help=True, help="Vocal beat alignment analysis: onsets, grid phase and drift."
)
vocal_app.add_typer(detect_app, name="detect")
vocal_app.add_typer(alignment_app, name="alignment")
vocal_app.add_typer(lyrics_app, name="lyrics")

RequiredBpm = Annotated[float, typer.Option("--bpm", help="Tempo in BPM.")]
SubdivisionOption = Annotated[
    int,
    typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32."),
]


def _alignment_report(path: Path, bpm: float, subdivision: int):
    from ...vocal.alignment import analyze_alignment

    require_path(path)
    try:
        return analyze_alignment(path, bpm, subdivision=subdivision)
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc


def vocal_alignment_analyze_impl(path: Path, bpm: float, subdivision: int = 16) -> CommandResult:
    from ...vocal.alignment import report_human_lines

    report = _alignment_report(path, bpm, subdivision)
    return CommandResult(data=report.to_dict(), human=report_human_lines(report))


def vocal_alignment_offset_impl(path: Path, bpm: float, subdivision: int = 16) -> CommandResult:
    report = _alignment_report(path, bpm, subdivision)
    if report.phase is None:
        raise CLIError("no vocal onsets detected", ExitCode.ERROR)
    data = {
        "bpm": report.bpm,
        "subdivision": report.subdivision,
        "grid_step_seconds": report.grid.step_seconds,
        **report.phase.to_dict(),
    }
    human = (
        f"phase: {report.phase.offset_seconds * 1000:.2f} ms  "
        f"step: {report.grid.step_seconds * 1000:.2f} ms  "
        f"median_error: {report.phase.median_error_ms:.2f} ms  "
        f"confidence: {report.phase.confidence:.2f}"
    )
    return CommandResult(data=data, human=human)


def vocal_alignment_drift_impl(path: Path, bpm: float, subdivision: int = 16) -> CommandResult:
    report = _alignment_report(path, bpm, subdivision)
    if report.timing is None:
        raise CLIError("no vocal onsets detected", ExitCode.ERROR)
    drift = report.timing.drift
    data = {
        "bpm": report.bpm,
        "subdivision": report.subdivision,
        **drift.to_dict(),
    }
    human = (
        f"diagnosis: {drift.diagnosis}  "
        f"global_offset: {drift.global_offset_seconds * 1000:.2f} ms  "
        f"drift: {drift.drift_ms_per_min:.1f} ms/min  "
        f"time_scale: {drift.time_scale:.5f}  "
        f"outliers: {len(drift.outlier_indices)}"
    )
    return CommandResult(data=data, human=human)


def _alignment_translate(fn):
    try:
        return fn()
    except CLIError:
        raise
    except FileNotFoundError as exc:
        raise CLIError(str(exc), ExitCode.NOT_FOUND) from exc
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc


def vocal_alignment_anchors_impl(
    path: Path, *, preset: str | None = None, subdivision: int = 16
) -> CommandResult:
    from ...vocal.alignment import config_from_options, extract_vocal_anchors

    require_path(path)
    cfg = config_from_options(preset=preset, subdivision=subdivision)
    anchors = _alignment_translate(lambda: extract_vocal_anchors(path, cfg))
    data = {
        "count": len(anchors),
        "anchors": [a.to_dict() for a in anchors],
        "config": cfg.to_dict(),
    }
    human = [f"anchors: {len(anchors)}"]
    human.extend(
        f"  {a.id}  {a.timeline_time_sec:.3f}s  {a.kind}  conf={a.confidence:.2f}"
        for a in anchors[:20]
    )
    return CommandResult(data=data, human=human)


def vocal_alignment_match_impl(
    path: Path,
    bpm: float,
    *,
    preset: str | None = None,
    subdivision: int = 16,
) -> CommandResult:
    from ...vocal.alignment import analyze_wav_alignment, config_from_options

    require_path(path)
    cfg = config_from_options(preset=preset, subdivision=subdivision)
    report = _alignment_translate(lambda: analyze_wav_alignment(path, bpm, config=cfg))
    metrics = report["timing"]["metrics"]
    human = [
        (
            f"strategy: {report['strategy']}  diagnosis: {report['diagnosis']}  "
            f"confidence: {report['confidence']:.2f}"
        ),
        (
            f"anchors: {report['anchor_count']}  matches: {len(report['matches'])}  "
            f"median: {metrics['median_absolute_ms']:.2f} ms  "
            f"p95: {metrics['p95_absolute_ms']:.2f} ms"
        ),
    ]
    return CommandResult(data=report, human=human)


def vocal_alignment_plan_impl(
    path: Path,
    bpm: float,
    *,
    preset: str | None = None,
    strength: float | None = None,
    subdivision: int = 16,
    mode: str = "adaptive",
    output: Path | None = None,
    preserve_pitch: bool = True,
) -> CommandResult:
    from ...vocal.alignment import (
        analyze_wav_alignment,
        config_from_options,
        create_alignment_plan,
        save_plan,
    )

    require_path(path)
    cfg = config_from_options(
        preset=preset,
        strength=strength,
        subdivision=subdivision,
        preserve_pitch=preserve_pitch,
    )
    analysis = _alignment_translate(lambda: analyze_wav_alignment(path, bpm, config=cfg))
    plan = _alignment_translate(lambda: create_alignment_plan(analysis, config=cfg, mode=mode))
    artifacts: list[str] = []
    if output is not None:
        target = _alignment_translate(lambda: save_plan(plan, output))
        artifacts.append(str(target))
    data = dict(plan)
    data["plan_file"] = str(output) if output is not None else None
    human = [
        (
            f"plan: {plan['plan_id']}  strategy: {plan['strategy']}  "
            f"confidence: {plan['confidence']:.2f}"
        ),
        f"operations: {len(plan['operations'])}" + (f"  file: {output}" if output else ""),
    ]
    for warning in plan.get("warnings") or []:
        human.append(f"warning: {warning}")
    return CommandResult(data=data, human=human, artifacts=artifacts)


def vocal_alignment_apply_impl(
    path: Path,
    plan_path: Path,
    *,
    output: Path | None = None,
    force: bool = False,
    preserve_pitch: bool | None = None,
) -> CommandResult:
    from ...core import AudioBuffer
    from ...vocal.alignment import apply_plan_to_audio, load_plan
    from ..context import write_buffer

    require_path(path)
    require_path(plan_path)
    plan = _alignment_translate(lambda: load_plan(plan_path))
    import hashlib

    current_fp = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    expected_fp = (plan.get("session") or {}).get("fingerprint")
    if expected_fp and expected_fp != current_fp:
        raise CLIError(
            "stale plan: audio file changed since planning; create a new plan", ExitCode.USAGE
        )
    if plan.get("safety", {}).get("requires_manual_review"):
        raise CLIError("plan requires manual review and cannot be applied", ExitCode.VALIDATION)
    audio = _alignment_translate(lambda: AudioBuffer.load(path))
    if preserve_pitch is not None:
        plan = {**plan, "config": {**plan.get("config", {}), "preserve_pitch": preserve_pitch}}
    corrected, meta = _alignment_translate(
        lambda: apply_plan_to_audio(audio, plan, preserve_pitch=preserve_pitch)
    )
    out = output if output is not None else path.with_name(f"{path.stem}-aligned.wav")
    written = _alignment_translate(lambda: write_buffer(corrected, out, src=path, force=force))
    data = {
        "plan_id": plan.get("plan_id"),
        "strategy": plan.get("strategy"),
        "source": str(path),
        "output": str(written),
        **meta,
    }
    human = [f"applied: {meta.get('applied')}  strategy: {plan.get('strategy')}  output: {written}"]
    return CommandResult(data=data, human=human, artifacts=[str(written)])


def vocal_alignment_check_impl(
    path: Path,
    bpm: float,
    *,
    subdivision: int = 16,
    max_median_ms: float = 25.0,
    max_p95_ms: float = 60.0,
    max_pitch_cents: float = 10.0,
    max_threshold_clicks: int = 0,
) -> CommandResult:
    from ...core import AudioBuffer
    from ...vocal.alignment import analyze_wav_alignment, check_clipping, detect_boundary_clicks

    require_path(path)
    analysis = _alignment_translate(lambda: analyze_wav_alignment(path, bpm, config=None))
    metrics = analysis["timing"]["metrics"]
    audio = _alignment_translate(lambda: AudioBuffer.load(path))
    clipping = check_clipping(audio)
    clicks = detect_boundary_clicks(audio, [1, audio.frames - 1]) if audio.frames > 2 else []
    issues: list[dict] = []
    if metrics["median_absolute_ms"] > max_median_ms:
        issues.append(
            {
                "code": "TIMING_MEDIAN",
                "severity": "error",
                "message": f"median {metrics['median_absolute_ms']:.2f} ms > {max_median_ms} ms",
            }
        )
    if metrics["p95_absolute_ms"] > max_p95_ms:
        issues.append(
            {
                "code": "TIMING_P95",
                "severity": "error",
                "message": f"p95 {metrics['p95_absolute_ms']:.2f} ms > {max_p95_ms} ms",
            }
        )
    if clipping > 0:
        issues.append(
            {
                "code": "CLIPPING",
                "severity": "error",
                "message": f"{clipping} clipped samples",
            }
        )
    if len(clicks) > max_threshold_clicks:
        issues.append(
            {
                "code": "BOUNDARY_CLICK",
                "severity": "error",
                "message": f"{len(clicks)} boundary click candidate(s)",
            }
        )
    passed = not issues
    data = {
        "passed": passed,
        "file": str(path),
        "diagnosis": analysis["diagnosis"],
        "strategy": analysis["strategy"],
        "metrics": {
            "median_absolute_ms": metrics["median_absolute_ms"],
            "p95_absolute_ms": metrics["p95_absolute_ms"],
            "clipping_samples": clipping,
            "boundary_clicks": clicks,
            "pitch_deviation_cents": None,
        },
        "thresholds": {
            "max_median_ms": max_median_ms,
            "max_p95_ms": max_p95_ms,
            "max_pitch_cents": max_pitch_cents,
            "max_boundary_clicks": max_threshold_clicks,
        },
        "issues": issues,
    }
    human = [
        (
            f"{'PASS' if passed else 'FAIL'}  median={metrics['median_absolute_ms']:.2f} ms  "
            f"p95={metrics['p95_absolute_ms']:.2f} ms  clipping={clipping}  clicks={len(clicks)}"
        )
    ]
    human.extend(f"  - {issue['message']}" for issue in issues)
    return CommandResult(
        data=data,
        human=human,
        warnings=[issue["message"] for issue in issues],
        status="ok" if passed else "failed",
        exit_code=0 if passed else int(ExitCode.VALIDATION),
    )


def vocal_alignment_fit_grid_impl(
    path: Path,
    *,
    bpm: float | None = None,
    meter: int = 4,
    preset: str | None = None,
    subdivision: int = 16,
) -> CommandResult:
    from ...vocal.alignment import config_from_options, fit_grid_to_vocal

    require_path(path)
    cfg = config_from_options(preset=preset, subdivision=subdivision)
    result = _alignment_translate(lambda: fit_grid_to_vocal(path, bpm=bpm, meter=meter, config=cfg))
    human = [
        (
            f"bpm: {result.get('bpm')}  meter: {result.get('meter')}/4  "
            f"confidence: {result.get('confidence', 0.0):.2f}  "
            f"ambiguous: {result.get('ambiguous')}  action: {result.get('recommended_action')}"
        ),
    ]
    for candidate in (result.get("downbeat_candidates") or [])[:3]:
        human.append(f"  downbeat {candidate['time_sec']:.3f}s  score={candidate['score']:.2f}")
    return CommandResult(data=result, human=human)


def vocal_alignment_doctor_impl() -> CommandResult:
    from ...vocal.alignment import RubberBandBackend

    try:
        import librosa
        import numpy
        import scipy

        deps = {
            "numpy": getattr(numpy, "__version__", "unknown"),
            "scipy": getattr(scipy, "__version__", "unknown"),
            "librosa": getattr(librosa, "__version__", "unknown"),
        }
    except ImportError as exc:  # pragma: no cover - pinned dependencies
        raise CLIError(f"missing dependency: {exc}", ExitCode.DEPENDENCY) from exc
    rubberband = RubberBandBackend()
    available = rubberband.available()
    warnings = []
    if not available:
        warnings.append(
            "Rubber Band CLI not found on PATH; time stretching uses the librosa "
            "phase-vocoder fallback (install rubberband for the preferred backend)"
        )
    data = {
        "ok": True,
        "dependencies": deps,
        "rubberband_available": available,
        "warp_backend": "rubberband" if available else "librosa-phase-vocoder",
        "warnings": warnings,
    }
    human = [
        f"dependencies: {', '.join(f'{k}={v}' for k, v in deps.items())}",
        f"rubberband: {'available' if available else 'missing (librosa fallback)'}",
    ]
    return CommandResult(data=data, human=human, warnings=warnings)


def _analyze_vocal(path: Path, bpm: float | None = None, key: str | None = None):
    from ...vocal import VocalAnalyzer

    require_path(path)
    try:
        return VocalAnalyzer.analyze(str(path), bpm=bpm, key=key)
    except Exception as exc:
        from ..errors import CLIError, ExitCode

        raise CLIError(f"vocal analysis failed: {exc}", ExitCode.ERROR) from exc


def vocal_analyze_impl(
    path: Path, bpm: float | None = None, key: str | None = None
) -> CommandResult:
    report = _analyze_vocal(path, bpm, key)
    human = [
        f"duration: {report.duration:.2f}s",
        f"phrases: {len(report.phrases)}",
        f"breath_regions: {len(report.breath_regions)}",
        f"silence_regions: {len(report.silence_regions)}",
        f"high_intensity_regions: {len(report.high_intensity_regions)}",
    ]
    for sec in report.suggested_sections:
        human.append(f"  {sec.start:.2f}-{sec.end:.2f}s: {sec.suggestion} ({sec.reason})")
    return CommandResult(data=report.to_dict(), human=human)


def vocal_detect_pitch_impl(
    path: Path, bpm: float | None = None, key: str | None = None
) -> CommandResult:
    report = _analyze_vocal(path, bpm, key)
    contour = report.pitch_contour
    voiced = contour.hz[contour.voiced] if len(contour.voiced) else contour.hz
    summary = {
        "frames": len(contour.time),
        "voiced_frames": int(contour.voiced.sum()) if len(contour.voiced) else 0,
        "min_hz": float(voiced.min()) if len(voiced) else None,
        "max_hz": float(voiced.max()) if len(voiced) else None,
        "times": [round(float(t), 3) for t in contour.time[:10]],
        "hz": [round(float(h), 2) for h in contour.hz[:10]],
    }
    human = (
        f"frames: {summary['frames']}, voiced: {summary['voiced_frames']}, "
        f"range: {summary['min_hz']} .. {summary['max_hz']} Hz"
    )
    return CommandResult(data=summary, human=human)


def vocal_detect_phrase_impl(
    path: Path, bpm: float | None = None, key: str | None = None
) -> CommandResult:
    report = _analyze_vocal(path, bpm, key)
    data = [{"start": p.start, "end": p.end} for p in report.phrases]
    human = [
        f"{i:02d}  {p['start']:.3f} - {p['end']:.3f}  ({p['end'] - p['start']:.3f}s)"
        for i, p in enumerate(data, 1)
    ]
    return CommandResult(data=data, human=human)


def vocal_detect_intensity_impl(
    path: Path, bpm: float | None = None, key: str | None = None
) -> CommandResult:
    report = _analyze_vocal(path, bpm, key)
    data = [
        {"start": r.start, "end": r.end, "score": r.score} for r in report.high_intensity_regions
    ]
    human = [
        f"{i:02d}  {r['start']:.3f} - {r['end']:.3f}  score={r['score']}"
        for i, r in enumerate(data, 1)
    ]
    return CommandResult(data=data, human=human)


def vocal_detect_breath_impl(
    path: Path, bpm: float | None = None, key: str | None = None
) -> CommandResult:
    report = _analyze_vocal(path, bpm, key)
    data = [region.to_dict() for region in report.breath_regions]
    human = [
        f"{i:02d}  {r['start']:.3f} - {r['end']:.3f}  score={r['score']}"
        for i, r in enumerate(data, 1)
    ]
    return CommandResult(data=data, human=human)


def vocal_detect_silence_impl(
    path: Path, bpm: float | None = None, key: str | None = None
) -> CommandResult:
    report = _analyze_vocal(path, bpm, key)
    data = [region.to_dict() for region in report.silence_regions]
    human = [
        f"{i:02d}  {r['start']:.3f} - {r['end']:.3f}  ({r['end'] - r['start']:.3f}s)"
        for i, r in enumerate(data, 1)
    ]
    return CommandResult(data=data, human=human)


@vocal_app.command("transcribe")
def vocal_transcribe(
    path: InputFile,
    provider: Annotated[
        str, typer.Option("--provider", help="Transcription provider: audioshake or local.")
    ] = "audioshake",
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            help="Provider model (AudioShake: alignment|transcription; "
            "local: default acestep-transcriber).",
        ),
    ] = None,
    language: Annotated[str, typer.Option("--language", help="ISO 639-1 code, or auto.")] = "auto",
    wait: WaitFlag = True,
    force: ForceOption = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output directory (default: managed storage)."),
    ] = None,
    timeout: Annotated[float, typer.Option("--timeout", help="Max wait time in seconds.")] = 600.0,
    poll_interval: Annotated[
        float, typer.Option("--poll-interval", help="Seconds between status checks.")
    ] = 5.0,
    device: DeviceOption = None,
    compute_type: ComputeTypeOption = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Lyrics SQLite cache path (default: XDG data dir)."),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Transcribe lyrics (or align) via AudioShake or a local model."""
    from .vocal_lyrics import vocal_lyrics_transcribe_impl

    run_command(
        "vocal transcribe",
        lambda: vocal_lyrics_transcribe_impl(
            path,
            provider=provider,
            model=model,
            language=language,
            wait=wait,
            force=force,
            output=output,
            timeout=timeout,
            poll_interval=poll_interval,
            device=device,
            compute_type=compute_type,
            db=db,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@vocal_app.command("analyze")
def vocal_analyze(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Analyze vocal pitch contour, phrases, breath, silence and intensity regions."""
    run_command(
        "vocal analyze",
        lambda: vocal_analyze_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
    )


@detect_app.command("pitch")
def vocal_detect_pitch(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Print the vocal pitch-contour summary."""
    run_command(
        "vocal detect pitch",
        lambda: vocal_detect_pitch_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
    )


@detect_app.command("phrase")
def vocal_detect_phrase(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List detected vocal phrase regions."""
    run_command(
        "vocal detect phrase",
        lambda: vocal_detect_phrase_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
    )


@detect_app.command("intensity")
def vocal_detect_intensity(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List high-intensity vocal regions (scream/peak candidates; confirm by ear)."""
    run_command(
        "vocal detect intensity",
        lambda: vocal_detect_intensity_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
    )


@detect_app.command("breath")
def vocal_detect_breath(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List heuristic breath regions (high spectral-flatness active spans)."""
    run_command(
        "vocal detect breath",
        lambda: vocal_detect_breath_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
    )


@detect_app.command("silence")
def vocal_detect_silence(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List detected silence regions."""
    run_command(
        "vocal detect silence",
        lambda: vocal_detect_silence_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("analyze")
def vocal_alignment_analyze(
    path: InputFile,
    bpm: RequiredBpm,
    subdivision: SubdivisionOption = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Analyze vocal onsets against a BPM grid: phase offset, drift and timing errors."""
    run_command(
        "vocal alignment analyze",
        lambda: vocal_alignment_analyze_impl(path, bpm, subdivision),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("offset")
def vocal_alignment_offset(
    path: InputFile,
    bpm: RequiredBpm,
    subdivision: SubdivisionOption = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Estimate the grid phase offset within one subdivision."""
    run_command(
        "vocal alignment offset",
        lambda: vocal_alignment_offset_impl(path, bpm, subdivision),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("drift")
def vocal_alignment_drift(
    path: InputFile,
    bpm: RequiredBpm,
    subdivision: SubdivisionOption = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Diagnose global offset, tempo drift and local timing errors."""
    run_command(
        "vocal alignment drift",
        lambda: vocal_alignment_drift_impl(path, bpm, subdivision),
        fmt=fmt,
        as_json=as_json,
    )


PresetOption = Annotated[
    str | None,
    typer.Option(
        "--preset", help="Groove preset: natural, bedroom-pop, indie-pop, rnb, pop, tight."
    ),
]
StrengthOption = Annotated[
    float | None,
    typer.Option("--strength", min=0.0, max=1.0, help="Correction strength 0..1."),
]


@alignment_app.command("anchors")
def vocal_alignment_anchors(
    path: InputFile,
    preset: PresetOption = None,
    subdivision: SubdivisionOption = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List detected vocal anchors, kinds and confidence."""
    run_command(
        "vocal alignment anchors",
        lambda: vocal_alignment_anchors_impl(path, preset=preset, subdivision=subdivision),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("match")
def vocal_alignment_match(
    path: InputFile,
    bpm: RequiredBpm,
    preset: PresetOption = None,
    subdivision: SubdivisionOption = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Match vocal anchors against a fixed grid anchored at t=0."""
    run_command(
        "vocal alignment match",
        lambda: vocal_alignment_match_impl(path, bpm, preset=preset, subdivision=subdivision),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("plan")
def vocal_alignment_plan(
    path: InputFile,
    bpm: RequiredBpm,
    preset: PresetOption = None,
    strength: StrengthOption = None,
    subdivision: SubdivisionOption = 16,
    mode: Annotated[
        str, typer.Option("--mode", help="Strategy mode: adaptive, shift, stretch, local, none.")
    ] = "adaptive",
    output: OptionalOutput = None,
    preserve_pitch: Annotated[
        bool,
        typer.Option(
            "--preserve-pitch/--no-preserve-pitch", help="Preserve pitch when stretching."
        ),
    ] = True,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Create a deterministic, validated alignment plan without changing audio."""
    run_command(
        "vocal alignment plan",
        lambda: vocal_alignment_plan_impl(
            path,
            bpm,
            preset=preset,
            strength=strength,
            subdivision=subdivision,
            mode=mode,
            output=output,
            preserve_pitch=preserve_pitch,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("apply")
def vocal_alignment_apply(
    path: InputFile,
    plan: Annotated[Path, typer.Option("--plan", help="Alignment plan JSON file.")],
    output: OptionalOutput = None,
    force: ForceOption = False,
    preserve_pitch: Annotated[
        bool | None,
        typer.Option("--preserve-pitch/--no-preserve-pitch", help="Override pitch preservation."),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply an alignment plan to a WAV into a new file (never overwrites source)."""
    run_command(
        "vocal alignment apply",
        lambda: vocal_alignment_apply_impl(
            path, plan, output=output, force=force, preserve_pitch=preserve_pitch
        ),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("check")
def vocal_alignment_check(
    path: InputFile,
    bpm: RequiredBpm,
    subdivision: SubdivisionOption = 16,
    max_median_ms: Annotated[
        float, typer.Option("--max-median-ms", help="QC median onset error limit.")
    ] = 25.0,
    max_p95_ms: Annotated[
        float, typer.Option("--max-p95-ms", help="QC p95 onset error limit.")
    ] = 60.0,
    max_pitch_cents: Annotated[
        float, typer.Option("--max-pitch-cents", help="QC pitch deviation limit.")
    ] = 10.0,
    max_boundary_clicks: Annotated[
        int, typer.Option("--max-boundary-clicks", help="QC boundary click limit.")
    ] = 0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Run timing/audio QC on an aligned WAV (exit 4 when QC fails)."""
    run_command(
        "vocal alignment check",
        lambda: vocal_alignment_check_impl(
            path,
            bpm,
            subdivision=subdivision,
            max_median_ms=max_median_ms,
            max_p95_ms=max_p95_ms,
            max_pitch_cents=max_pitch_cents,
            max_threshold_clicks=max_boundary_clicks,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("fit-grid")
def vocal_alignment_fit_grid(
    path: InputFile,
    bpm: BpmOption = None,
    meter: Annotated[int, typer.Option("--meter", min=1, help="Beats per bar.")] = 4,
    preset: PresetOption = None,
    subdivision: SubdivisionOption = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Grid-to-Vocal: suggest BPM and downbeat candidates from a vocal."""
    run_command(
        "vocal alignment fit-grid",
        lambda: vocal_alignment_fit_grid_impl(
            path, bpm=bpm, meter=meter, preset=preset, subdivision=subdivision
        ),
        fmt=fmt,
        as_json=as_json,
    )


@alignment_app.command("doctor")
def vocal_alignment_doctor(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Check alignment dependencies and warp backend availability."""
    run_command(
        "vocal alignment doctor",
        vocal_alignment_doctor_impl,
        fmt=fmt,
        as_json=as_json,
    )


# Deprecated aliases (kept in this module so the old `tk vocal <cmd>` paths still exist).
@vocal_app.command("phrases", hidden=True)
def vocal_phrases(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk vocal detect phrase`."""
    run_command(
        "vocal phrases",
        lambda: vocal_detect_phrase_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )


@vocal_app.command("pitch", hidden=True)
def vocal_pitch(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk vocal detect pitch`."""
    run_command(
        "vocal pitch",
        lambda: vocal_detect_pitch_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )


@vocal_app.command("intensity", hidden=True)
def vocal_intensity(
    path: InputFile,
    bpm: BpmOption = None,
    key: KeyOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk vocal detect intensity`."""
    run_command(
        "vocal intensity",
        lambda: vocal_detect_intensity_impl(path, bpm, key),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )
