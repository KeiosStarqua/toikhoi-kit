"""`tk harmony` commands: progression validation, chords, melodies and basslines."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import load_yaml_json, run_command
from ..errors import CLIError, ExitCode, parse_csv, require_path
from ..options import (
    BpmOption,
    InputFile,
    JsonFlag,
    KeyOption,
    OptionalOutput,
    OutputFormat,
)
from ..output import CommandResult

harmony_app = typer.Typer(no_args_is_help=True, help="Harmony, chords, melodies and basslines.")
chord_app = typer.Typer(no_args_is_help=True, help="Inspect chord symbols and supported qualities.")
voicing_app = typer.Typer(no_args_is_help=True, help="Generate chord voicings.")
melody_app = typer.Typer(no_args_is_help=True, help="Analyze melodies.")
bassline_app = typer.Typer(no_args_is_help=True, help="Generate basslines from progressions.")
harmony_app.add_typer(chord_app, name="chord")
harmony_app.add_typer(voicing_app, name="voicing")
harmony_app.add_typer(melody_app, name="melody")
harmony_app.add_typer(bassline_app, name="bassline")


def harmony_validate_impl(
    file: Path | None = None,
    *,
    chords: str | None = None,
    key: str | None = None,
    bpm: float = 120.0,
) -> CommandResult:
    from ...theory import HarmonyEngine

    chord_list: list[str] = []
    file_key: str | None = None
    if file is not None:
        data = load_yaml_json(file)
        if isinstance(data, list):
            chord_list = [str(item) for item in data]
        elif isinstance(data, dict):
            raw = data.get("chords") or []
            chord_list = [str(item) for item in raw] if isinstance(raw, list) else []
            file_key = data.get("key")
        else:
            raise CLIError(
                "chords file must be a YAML list or mapping with 'chords'",
                ExitCode.VALIDATION,
            )
    if chords:
        chord_list = parse_csv(chords)
    if not chord_list:
        raise CLIError("provide a chords file or --chords 'C, G, Am, F'", ExitCode.USAGE)
    engine = HarmonyEngine(key=key or file_key or "C major", bpm=bpm)
    report = engine.validate_progression(chord_list)
    data = {
        "ok": report.ok,
        "key": report.key,
        "items": [
            {
                "symbol": item.symbol,
                "degree": item.degree_label,
                "diatonic": item.diatonic,
                "notes": item.notes,
                "issues": item.issues,
            }
            for item in report.items
        ],
        "issues": report.issues,
    }
    human = [f"{'OK' if report.ok else 'INVALID'}  key={report.key}"]
    for item in report.items:
        suffix = "" if item.diatonic else "  (non-diatonic)"
        human.append(f"  {item.symbol:<10} {item.degree_label:<6}{suffix}")
        for issue in item.issues:
            human.append(f"    - {issue}")
    for issue in report.issues:
        human.append(f"  issue: {issue}")
    return CommandResult(
        data=data,
        human=human,
        warnings=list(report.issues),
        status="ok" if report.ok else "failed",
        exit_code=0 if report.ok else int(ExitCode.VALIDATION),
    )


def harmony_suggest_impl(
    key: str = "C major", bars: int = 4, progression: str | None = None
) -> CommandResult:
    from ...theory import HarmonyEngine

    engine = HarmonyEngine(key=key)
    tokens = parse_csv(progression) if progression else None
    chords = engine.suggest_chords(bars=bars, progression=tokens)
    return CommandResult(
        data={"key": key, "bars": bars, "chords": chords},
        human=" | ".join(chords),
    )


def harmony_transpose_impl(
    chords: str,
    *,
    key: str = "C major",
    to_key: str | None = None,
    semitones: int | None = None,
) -> CommandResult:
    from ...theory import HarmonyEngine

    chord_list = parse_csv(chords)
    if not chord_list:
        raise CLIError("provide --chords 'C, G, Am, F'", ExitCode.USAGE)
    if (to_key is None) == (semitones is None):
        raise CLIError("provide exactly one of --to-key or --semitones", ExitCode.USAGE)
    engine = HarmonyEngine(key=key)
    data: dict[str, Any]
    if to_key is not None:
        result = engine.to_key(chord_list, to_key)
        data = {
            "key": engine.key,
            "to_key": to_key,
            "chords": result,
        }
    else:
        steps = int(semitones or 0)
        result = engine.transpose_progression(chord_list, steps)
        data = {
            "key": engine.key,
            "semitones": steps,
            "chords": result,
        }
    return CommandResult(data=data, human=" | ".join(result))


def harmony_chord_inspect_impl(symbol: str) -> CommandResult:
    from ...theory import parse_chord

    chord = parse_chord(symbol)
    data = {
        "symbol": chord.symbol,
        "root": chord.root_name,
        "root_pc": chord.root_pc,
        "quality": chord.quality,
        "intervals": list(chord.intervals),
        "pitch_classes": list(chord.pitch_classes),
        "notes": chord.note_names,
    }
    human = [f"{chord.symbol}: {' '.join(chord.note_names)} (quality={chord.quality})"]
    return CommandResult(data=data, human=human)


def harmony_chord_list_impl() -> CommandResult:
    from ...theory.chords import QUALITY_INTERVALS, QUALITY_SUFFIX

    data = [
        {
            "quality": quality,
            "suffix": QUALITY_SUFFIX[quality],
            "intervals": list(intervals),
        }
        for quality, intervals in QUALITY_INTERVALS.items()
    ]
    human = [
        f"{item['quality']:<8} suffix={item['suffix']!r:<8} intervals={item['intervals']}"
        for item in data
    ]
    return CommandResult(data=data, human=human)


def harmony_voicing_generate_impl(
    chord: str,
    *,
    inversion: int = 0,
    octave: int = 4,
    out: Path | None = None,
    bpm: float = 120.0,
) -> CommandResult:
    from ...midi import Note, write_midi
    from ...theory import HarmonyEngine, parse_chord

    engine = HarmonyEngine(bpm=bpm)
    pitches = engine.generate_voicings(chord, inversion=inversion, octave=octave)
    parsed = parse_chord(chord)
    data: dict[str, Any] = {
        "chord": parsed.symbol,
        "inversion": inversion,
        "octave": octave,
        "pitches": pitches,
        "note_names": [engine.note_name(pitch) for pitch in pitches],
    }
    human = [
        (
            f"{parsed.symbol} inversion={inversion} octave={octave}: "
            f"{' '.join(data['note_names'])} "
            f"(MIDI {', '.join(str(p) for p in pitches)})"
        )
    ]
    artifacts: list[str] = []
    if out is not None:
        notes = [Note(start=0.0, duration=4.0, pitch=pitch) for pitch in pitches]
        path = write_midi(out, notes, bpm=bpm, name="Voicing")
        data["out"] = str(path)
        human.append(f"Wrote {path}")
        artifacts = [str(path)]
    return CommandResult(data=data, human=human, artifacts=artifacts)


def harmony_melody_analyze_impl(path: Path, key: str = "C major") -> CommandResult:
    from ...theory import analyze_melody

    require_path(path)
    analysis = analyze_melody(str(path), key=key)
    notes = [
        {
            "start": note.start,
            "duration": note.duration,
            "pitch": note.pitch,
            "velocity": note.velocity,
        }
        for note in analysis.notes
    ]
    data = {
        "path": str(path),
        "key": key,
        "note_count": len(notes),
        "pitch_classes": analysis.pitch_classes,
        "low_pitch": analysis.low_pitch,
        "high_pitch": analysis.high_pitch,
        "note_names": analysis.note_names,
        "notes": notes,
    }
    human = [
        f"notes: {len(notes)}  range: {analysis.low_pitch}..{analysis.high_pitch}",
        (
            f"low: {analysis.note_names[0] if analysis.note_names else '-'}  "
            f"high: {analysis.note_names[-1] if analysis.note_names else '-'}"
        ),
    ]
    return CommandResult(data=data, human=human)


def harmony_bassline_generate_impl(
    *,
    progression: str | None = None,
    key: str = "C major",
    bpm: float = 120.0,
    bars: int = 4,
    bars_per_chord: int = 1,
    octave: int = 2,
    pattern: str = "roots",
    out: Path | None = None,
) -> CommandResult:
    from ...midi import write_midi
    from ...theory import HarmonyEngine

    engine = HarmonyEngine(key=key, bpm=bpm)
    tokens = parse_csv(progression) if progression else None
    if tokens is None:
        tokens = engine.suggest_chords(bars=bars)
    notes = engine.generate_bassline(
        progression=tokens,
        bars_per_chord=bars_per_chord,
        octave=octave,
        pattern=pattern,
    )
    serialized_notes = [
        {
            "start": note.start,
            "duration": note.duration,
            "pitch": note.pitch,
            "velocity": note.velocity,
        }
        for note in notes
    ]
    data: dict[str, Any] = {
        "key": engine.key,
        "bpm": bpm,
        "pattern": pattern,
        "octave": octave,
        "bars_per_chord": bars_per_chord,
        "progression": tokens,
        "note_count": len(notes),
        "notes": serialized_notes,
    }
    human = [f"{len(notes)} note(s) {pattern} pattern in {engine.key} at {bpm:g} BPM"]
    artifacts: list[str] = []
    if out is not None:
        path = write_midi(out, notes, bpm=bpm, name="Bassline")
        data["out"] = str(path)
        human = [f"Wrote {path} ({len(notes)} notes, {bpm:g} BPM)"]
        artifacts = [str(path)]
    return CommandResult(data=data, human=human, artifacts=artifacts)


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@harmony_app.command("validate")
def harmony_validate(
    file: Annotated[
        Path | None,
        typer.Argument(help="YAML/JSON chords file (list or mapping with 'chords')."),
    ] = None,
    chords: Annotated[
        str | None, typer.Option("--chords", help="Comma-separated chord symbols.")
    ] = None,
    key: KeyOption = None,
    bpm: BpmOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate a chord progression against a key."""
    run_command(
        "harmony validate",
        lambda: harmony_validate_impl(
            file, chords=chords, key=key, bpm=bpm if bpm is not None else 120.0
        ),
        fmt=fmt,
        as_json=as_json,
    )


@harmony_app.command("suggest")
def harmony_suggest(
    key: Annotated[str, typer.Option("--key")] = "C major",
    bars: Annotated[int, typer.Option("--bars", min=1)] = 4,
    progression: Annotated[
        str | None, typer.Option("--progression", help="Comma-separated chord/roman tokens.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Suggest a diatonic chord progression in a key."""
    run_command(
        "harmony suggest",
        lambda: harmony_suggest_impl(key=key, bars=bars, progression=progression),
        fmt=fmt,
        as_json=as_json,
    )


@harmony_app.command("transpose")
def harmony_transpose(
    chords: Annotated[str, typer.Option("--chords", help="Comma-separated chord symbols.")],
    key: Annotated[str, typer.Option("--key", help="Source key.")] = "C major",
    to_key: Annotated[
        str | None, typer.Option("--to-key", help="Target key to transpose into.")
    ] = None,
    semitones: Annotated[
        int | None, typer.Option("--semitones", help="Shift by semitones.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Transpose chord symbols into a key or by semitones."""
    run_command(
        "harmony transpose",
        lambda: harmony_transpose_impl(chords, key=key, to_key=to_key, semitones=semitones),
        fmt=fmt,
        as_json=as_json,
    )


@chord_app.command("inspect")
def harmony_chord_inspect(
    symbol: Annotated[str, typer.Argument(help="Chord symbol, e.g. Dbmaj7.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect a chord symbol's root, quality, intervals and notes."""
    run_command(
        "harmony chord inspect",
        lambda: harmony_chord_inspect_impl(symbol),
        fmt=fmt,
        as_json=as_json,
    )


@chord_app.command("list")
def harmony_chord_list(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List supported chord qualities."""
    run_command(
        "harmony chord list",
        harmony_chord_list_impl,
        fmt=fmt,
        as_json=as_json,
    )


@voicing_app.command("generate")
def harmony_voicing_generate(
    chord: Annotated[str, typer.Argument(help="Chord symbol, e.g. Bbm7.")],
    inversion: Annotated[int, typer.Option("--inversion", min=0)] = 0,
    octave: Annotated[int, typer.Option("--octave")] = 4,
    out: OptionalOutput = None,
    bpm: BpmOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Generate closed-position MIDI pitches for a chord voicing."""
    run_command(
        "harmony voicing generate",
        lambda: harmony_voicing_generate_impl(
            chord,
            inversion=inversion,
            octave=octave,
            out=out,
            bpm=bpm if bpm is not None else 120.0,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@melody_app.command("analyze")
def harmony_melody_analyze(
    path: InputFile,
    key: Annotated[str, typer.Option("--key", help="Key for note spelling.")] = "C major",
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Analyze a MIDI melody's notes, pitch classes and range."""
    run_command(
        "harmony melody analyze",
        lambda: harmony_melody_analyze_impl(path, key=key),
        fmt=fmt,
        as_json=as_json,
    )


@bassline_app.command("generate")
def harmony_bassline_generate(
    progression: Annotated[
        str | None,
        typer.Option("--progression", help="Comma-separated chords or roman numerals."),
    ] = None,
    key: Annotated[str, typer.Option("--key")] = "C major",
    bpm: BpmOption = None,
    bars: Annotated[int, typer.Option("--bars", min=1)] = 4,
    bars_per_chord: Annotated[int, typer.Option("--bars-per-chord", min=1)] = 1,
    octave: Annotated[int, typer.Option("--octave")] = 2,
    pattern: Annotated[
        str, typer.Option("--pattern", help="roots | root_fifth | pulse.")
    ] = "roots",
    out: OptionalOutput = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Generate a beat-based bassline and optionally write it as MIDI."""
    run_command(
        "harmony bassline generate",
        lambda: harmony_bassline_generate_impl(
            progression=progression,
            key=key,
            bpm=bpm if bpm is not None else 120.0,
            bars=bars,
            bars_per_chord=bars_per_chord,
            octave=octave,
            pattern=pattern,
            out=out,
        ),
        fmt=fmt,
        as_json=as_json,
    )
