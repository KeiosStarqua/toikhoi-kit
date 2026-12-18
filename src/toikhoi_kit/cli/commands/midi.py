"""`tk midi` commands: MIDI inspection, validation and creation."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from ..context import load_yaml_json, run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import (
    BpmOption,
    ConfigOption,
    ForceOption,
    InputFile,
    JsonFlag,
    OutputFormat,
    OutputOption,
)
from ..output import CommandResult

if TYPE_CHECKING:
    from ...midi import Note

midi_app = typer.Typer(no_args_is_help=True, help="MIDI inspection, validation and creation.")


def _note_dict(note: Note) -> dict[str, Any]:
    return {
        "start": note.start,
        "duration": note.duration,
        "pitch": note.pitch,
        "velocity": note.velocity,
    }


def midi_inspect_impl(path: Path) -> CommandResult:
    from ...midi import read_midi

    require_path(path)
    try:
        clip = read_midi(path)
    except Exception as exc:
        raise CLIError(f"cannot read MIDI {path}: {exc}", ExitCode.ERROR) from exc
    notes = [_note_dict(note) for note in clip.notes]
    data = {
        "path": str(path),
        "name": clip.name,
        "bpm": clip.bpm,
        "ticks_per_beat": clip.ticks_per_beat,
        "note_count": len(notes),
        "duration_beats": max((note.end for note in clip.notes), default=0.0),
        "low_pitch": min((note.pitch for note in clip.notes), default=None),
        "high_pitch": max((note.pitch for note in clip.notes), default=None),
        "notes": notes,
    }
    human = [
        (
            f"name: {clip.name or '-'}  bpm: {clip.bpm:.2f}  "
            f"ticks_per_beat: {clip.ticks_per_beat}  notes: {len(notes)}"
        ),
        (
            f"range: {data['low_pitch']}..{data['high_pitch']}  "
            f"duration_beats: {data['duration_beats']:.2f}"
        ),
    ]
    return CommandResult(data=data, human=human)


def midi_validate_impl(path: Path) -> CommandResult:
    from ...midi import read_midi

    require_path(path)
    issues: list[str] = []
    try:
        clip = read_midi(path)
    except Exception as exc:
        raise CLIError(f"cannot read MIDI {path}: {exc}", ExitCode.VALIDATION) from exc
    if clip.bpm <= 0:
        issues.append("bpm must be positive")
    if clip.ticks_per_beat <= 0:
        issues.append("ticks_per_beat must be positive")
    if not clip.notes:
        issues.append("MIDI file has no notes")
    for index, note in enumerate(clip.notes, start=1):
        if note.start < 0 or note.duration <= 0:
            issues.append(f"note {index}: invalid start/duration")
        if not 0 <= note.pitch <= 127:
            issues.append(f"note {index}: pitch out of range")
    ok = not issues
    human = (
        [f"OK  {path} ({len(clip.notes)} notes, {clip.bpm:.2f} BPM)"]
        if ok
        else [f"INVALID  {path}", *[f"  - {issue}" for issue in issues]]
    )
    return CommandResult(
        data={
            "path": str(path),
            "ok": ok,
            "issues": issues,
            "note_count": len(clip.notes),
            "bpm": clip.bpm,
        },
        human=human,
        warnings=issues,
        status="ok" if ok else "failed",
        exit_code=0 if ok else int(ExitCode.VALIDATION),
    )


def midi_create_impl(
    config: Path,
    out: Path,
    *,
    bpm: float | None = None,
    drum: bool | None = None,
    force: bool = False,
) -> CommandResult:
    from ...midi import Note, write_midi

    raw = load_yaml_json(config)
    if not isinstance(raw, dict):
        raise CLIError("MIDI config must be a mapping", ExitCode.VALIDATION)
    raw_notes = raw.get("notes")
    if raw_notes is None:
        raw_notes = []
    if not isinstance(raw_notes, list):
        raise CLIError("MIDI config 'notes' must be a list", ExitCode.VALIDATION)
    notes: list[Note] = []
    for index, item in enumerate(raw_notes, start=1):
        if not isinstance(item, dict):
            raise CLIError(f"notes[{index}] must be a mapping", ExitCode.VALIDATION)
        try:
            notes.append(
                Note(
                    start=float(item["start"]),
                    duration=float(item["duration"]),
                    pitch=int(item["pitch"]),
                    velocity=int(item.get("velocity", 100)),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise CLIError(f"notes[{index}]: {exc}", ExitCode.VALIDATION) from exc
    resolved_bpm = float(bpm if bpm is not None else raw.get("bpm", 120.0))
    is_drum = bool(raw.get("drum", False)) if drum is None else drum
    program = int(raw.get("program", 0))
    channel = int(raw.get("channel", 0))
    ticks_per_beat = int(raw.get("ticks_per_beat", 960))
    name = str(raw.get("name") or path_stem(out))
    if out.exists() and not force:
        raise CLIError(f"output exists: {out} (pass --force to overwrite)", ExitCode.USAGE)
    try:
        written = write_midi(
            out,
            notes,
            bpm=resolved_bpm,
            program=program,
            channel=channel,
            is_drum=is_drum,
            name=name,
            ticks_per_beat=ticks_per_beat,
        )
    except Exception as exc:
        raise CLIError(f"could not write MIDI {out}: {exc}", ExitCode.ERROR) from exc
    data = {
        "out": str(written),
        "bpm": resolved_bpm,
        "name": name,
        "is_drum": is_drum,
        "note_count": len(notes),
        "ticks_per_beat": ticks_per_beat,
    }
    human = f"Wrote {written} ({len(notes)} notes, {resolved_bpm:g} BPM)"
    return CommandResult(data=data, human=human, artifacts=[str(written)])


def path_stem(path: Path) -> str:
    return path.stem


@midi_app.command("inspect")
def midi_inspect(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect a Standard MIDI File's tempo, grid and notes."""
    run_command("midi inspect", lambda: midi_inspect_impl(path), fmt=fmt, as_json=as_json)


@midi_app.command("validate")
def midi_validate(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate a Standard MIDI File."""
    run_command("midi validate", lambda: midi_validate_impl(path), fmt=fmt, as_json=as_json)


@midi_app.command("create")
def midi_create(
    out: OutputOption,
    config: ConfigOption,
    bpm: BpmOption = None,
    drum: Annotated[
        bool | None, typer.Option("--drum/--melodic", help="Write as a drum track (channel 10).")
    ] = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Create a MIDI file from a YAML/JSON note config."""
    run_command(
        "midi create",
        lambda: midi_create_impl(config, out, bpm=bpm, drum=drum, force=force),
        fmt=fmt,
        as_json=as_json,
    )
