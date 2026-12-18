"""`tk vocal` commands: heuristic vocal analysis and region detection."""

from __future__ import annotations

from pathlib import Path

import typer

from ..context import run_command
from ..errors import require_path
from ..options import BpmOption, InputFile, JsonFlag, KeyOption, OutputFormat
from ..output import CommandResult

vocal_app = typer.Typer(no_args_is_help=True, help="Vocal analysis and region detection.")
detect_app = typer.Typer(no_args_is_help=True, help="Detect vocal regions and pitch contour.")
vocal_app.add_typer(detect_app, name="detect")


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
