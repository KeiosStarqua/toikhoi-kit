"""`tk arrangement` commands: song YAML/IR inspection, validation and diffing."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from ..context import run_command, write_json
from ..errors import CLIError, ExitCode
from ..options import (
    ForceOption,
    InputFile,
    JsonFlag,
    KeyOption,
    OutputFormat,
)
from ..output import CommandResult

if TYPE_CHECKING:
    from ...arrangement import Song

arrangement_app = typer.Typer(
    no_args_is_help=True, help="Song structure, arrangement IR and validation."
)
section_app = typer.Typer(no_args_is_help=True, help="Inspect arrangement sections.")
track_app = typer.Typer(no_args_is_help=True, help="Inspect arrangement tracks.")
arrangement_app.add_typer(section_app, name="section")
arrangement_app.add_typer(track_app, name="track")


def _load_song(path: Path) -> Song:
    from ...arrangement import load_song
    from ..errors import require_path

    require_path(path)
    try:
        return load_song(path)
    except Exception as exc:
        raise CLIError(f"cannot load arrangement {path}: {exc}", ExitCode.ERROR) from exc


def _ir_dict(song: Song) -> dict[str, Any]:
    ir = song.to_ir()
    return ir.model_dump() if hasattr(ir, "model_dump") else dict(ir)


def arrangement_init_impl(
    out: Path,
    *,
    name: str | None = None,
    bpm: float = 120.0,
    key: str | None = None,
) -> CommandResult:
    from ...arrangement import Song, save_song

    song = Song(name=name or out.stem, bpm=bpm, key=key)
    try:
        path = save_song(song, out)
    except Exception as exc:
        raise CLIError(f"could not write {out}: {exc}", ExitCode.ERROR) from exc
    return CommandResult(
        data={"out": str(path), "song": song.to_dict()},
        human=f"Wrote {path} ({song.bpm:g} BPM)",
        artifacts=[str(path)],
    )


def arrangement_inspect_impl(path: Path) -> CommandResult:
    song = _load_song(path)
    data = _ir_dict(song)
    issues = song.validate()
    data["issues"] = issues
    human = [
        (f"name: {song.name}  bpm: {song.bpm}  key: {song.key}  total_bars: {song.total_bars}")
    ]
    for sec in data.get("sections", []):
        human.append(
            f"  {sec.get('name'):<12} bars={sec.get('bars')} "
            f"start_bar={sec.get('start_bar')} tracks={','.join(sec.get('tracks', []))}"
        )
    if issues:
        human.append("issues:")
        human.extend(f"  - {issue}" for issue in issues)
    return CommandResult(data=data, human=human, warnings=list(issues))


def arrangement_validate_impl(path: Path) -> CommandResult:
    song = _load_song(path)
    issues = song.validate()
    if not issues:
        human = [f"OK  {path} ({song.total_bars} bars, {len(song.tracks)} tracks)"]
    else:
        human = [f"INVALID  {path}", *[f"  - {issue}" for issue in issues]]
    return CommandResult(
        data={"ok": not issues, "issues": issues},
        human=human,
        warnings=list(issues),
        status="ok" if not issues else "failed",
        exit_code=0 if not issues else int(ExitCode.VALIDATION),
    )


def arrangement_diff_impl(a: Path, b: Path) -> CommandResult:
    from ...arrangement import diff_arrangements

    changes = diff_arrangements(_load_song(a), _load_song(b))
    return CommandResult(
        data=changes,
        human=list(changes) if changes else "No differences.",
    )


def arrangement_build_impl(path: Path, out: Path | None = None) -> CommandResult:
    song = _load_song(path)
    issues = song.validate()
    if issues:
        raise CLIError("arrangement invalid: " + "; ".join(issues), ExitCode.VALIDATION)
    data = _ir_dict(song)
    target = out or Path("out") / f"{path.stem}.ir.json"
    write_json(target, data)
    return CommandResult(
        data={"out": str(target)},
        human=f"Wrote {target}",
        artifacts=[str(target)],
    )


def arrangement_section_list_impl(path: Path) -> CommandResult:
    song = _load_song(path)
    sections = _ir_dict(song).get("sections", [])
    human = [
        f"{sec['name']:<12} bars={sec['bars']} start_bar={sec['start_bar']} "
        f"tracks={','.join(sec.get('tracks', []))}"
        for sec in sections
    ]
    return CommandResult(data=sections, human=human)


def arrangement_section_inspect_impl(path: Path, name: str) -> CommandResult:
    song = _load_song(path)
    sections = _ir_dict(song).get("sections", [])
    for sec in sections:
        if sec.get("name") == name:
            human = [
                (
                    f"{sec['name']}: bars={sec['bars']} start_bar={sec['start_bar']} "
                    f"start_time={sec.get('start_time')} tracks={','.join(sec.get('tracks', []))}"
                )
            ]
            for point in sec.get("automation") or []:
                human.append(
                    f"  automation {point.get('track')}.{point.get('parameter')} "
                    f"@bar {point.get('bar', 0)} = {point.get('value')}"
                )
            return CommandResult(data=sec, human=human)
    raise CLIError(f"section not found: {name}", ExitCode.NOT_FOUND)


def arrangement_track_list_impl(path: Path) -> CommandResult:
    song = _load_song(path)
    tracks = _ir_dict(song).get("tracks", [])
    human = [f"{track['name']}: sections={','.join(track.get('sections', []))}" for track in tracks]
    return CommandResult(data=tracks, human=human)


def arrangement_track_inspect_impl(path: Path, name: str) -> CommandResult:
    song = _load_song(path)
    tracks = _ir_dict(song).get("tracks", [])
    for track in tracks:
        if track.get("name") == name:
            return CommandResult(
                data=track,
                human=f"{track['name']}: sections={','.join(track.get('sections', []))}",
            )
    raise CLIError(f"track not found: {name}", ExitCode.NOT_FOUND)


@arrangement_app.command("init")
def arrangement_init(
    out: Annotated[
        Path,
        typer.Option("--output", "-o", "--out", help="Output arrangement YAML path."),
    ] = Path("arrangement.yaml"),
    name: Annotated[str | None, typer.Option("--name")] = None,
    bpm: Annotated[float, typer.Option("--bpm", min=0.1)] = 120.0,
    key: KeyOption = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Create a skeleton arrangement YAML file."""
    if out.exists() and not force:
        raise typer.BadParameter(f"output exists: {out} (pass --force to overwrite)")
    run_command(
        "arrangement init",
        lambda: arrangement_init_impl(out, name=name, bpm=bpm, key=key),
        fmt=fmt,
        as_json=as_json,
    )


@arrangement_app.command("inspect")
def arrangement_inspect(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect an arrangement YAML and print its IR summary."""
    run_command(
        "arrangement inspect",
        lambda: arrangement_inspect_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@arrangement_app.command("validate")
def arrangement_validate(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate an arrangement YAML file."""
    run_command(
        "arrangement validate",
        lambda: arrangement_validate_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@arrangement_app.command("diff")
def arrangement_diff(
    a: InputFile,
    b: Annotated[Path, typer.Argument(help="Second arrangement YAML.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Diff two arrangement YAML files."""
    run_command(
        "arrangement diff",
        lambda: arrangement_diff_impl(a, b),
        fmt=fmt,
        as_json=as_json,
    )


@arrangement_app.command("build")
def arrangement_build(
    path: InputFile,
    out: Annotated[
        Path | None, typer.Option("--output", "-o", "--out", help="Output IR JSON path.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate an arrangement and write its DAW-agnostic IR JSON."""
    run_command(
        "arrangement build",
        lambda: arrangement_build_impl(path, out),
        fmt=fmt,
        as_json=as_json,
    )


@section_app.command("list")
def arrangement_section_list(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List sections in an arrangement."""
    run_command(
        "arrangement section list",
        lambda: arrangement_section_list_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@section_app.command("inspect")
def arrangement_section_inspect(
    path: InputFile,
    name: Annotated[str, typer.Argument(help="Section name.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect one arrangement section."""
    run_command(
        "arrangement section inspect",
        lambda: arrangement_section_inspect_impl(path, name),
        fmt=fmt,
        as_json=as_json,
    )


@track_app.command("list")
def arrangement_track_list(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List tracks and the sections they appear in."""
    run_command(
        "arrangement track list",
        lambda: arrangement_track_list_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@track_app.command("inspect")
def arrangement_track_inspect(
    path: InputFile,
    name: Annotated[str, typer.Argument(help="Track name.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect one arrangement track."""
    run_command(
        "arrangement track inspect",
        lambda: arrangement_track_inspect_impl(path, name),
        fmt=fmt,
        as_json=as_json,
    )
