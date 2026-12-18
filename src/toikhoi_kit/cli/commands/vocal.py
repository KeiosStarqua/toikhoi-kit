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
