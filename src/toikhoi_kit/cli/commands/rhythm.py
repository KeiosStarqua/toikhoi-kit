"""`tk rhythm` commands: drum presets, MIDI export, rendering and auditioning."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import run_command, write_buffer
from ..errors import CLIError, ExitCode
from ..options import (
    BarsOption,
    BpmOption,
    ForceOption,
    JsonFlag,
    OutputFormat,
    OutputOption,
    SampleRateOption,
    SeedOption,
)
from ..output import CommandResult

rhythm_app = typer.Typer(no_args_is_help=True, help="Rhythm, drum patterns and presets.")
preset_app = typer.Typer(no_args_is_help=True, help="Inspect built-in drum presets.")
rhythm_app.add_typer(preset_app, name="preset")


def _load_pattern(
    preset: str, bpm: float | None, bars: int | None, seed: int, humanize: bool
) -> Any:
    from ...rhythm import list_presets, load_preset

    name = preset.replace("-", "_")
    pattern: Any
    try:
        pattern = load_preset(name, bpm=bpm, bars=bars)
    except Exception as exc:
        raise CLIError(
            f"{exc} (available: {', '.join(list_presets())})", ExitCode.NOT_FOUND
        ) from exc
    if humanize:
        pattern = pattern.humanize(seed=seed)
    return pattern


def rhythm_preset_list_impl() -> CommandResult:
    from ...rhythm import list_presets

    presets = list_presets()
    return CommandResult(data=presets, human=list(presets))


def rhythm_preset_inspect_impl(name: str) -> CommandResult:
    pattern = _load_pattern(name, None, None, 0, False)
    events = [
        {
            "start": note.start,
            "duration": note.duration,
            "pitch": note.pitch,
            "velocity": note.velocity,
        }
        for note in pattern.events()
    ]
    data: dict[str, Any] = {
        "name": name.replace("-", "_"),
        "bpm": pattern.bpm,
        "bars": pattern.bars,
        "steps_per_bar": pattern.steps_per_bar,
        "beats_per_bar": pattern.beats_per_bar,
        "seed": pattern.seed,
        "event_count": len(events),
        "events": events,
    }
    human = [
        (
            f"{data['name']}: bpm={pattern.bpm:g} bars={pattern.bars} "
            f"steps_per_bar={pattern.steps_per_bar} events={len(events)}"
        )
    ]
    return CommandResult(data=data, human=human)


def rhythm_export_midi_impl(
    out: Path,
    *,
    preset: str = "bedroom_pop",
    bpm: float | None = None,
    bars: int | None = None,
    seed: int = 0,
    humanize: bool = True,
) -> CommandResult:
    pattern = _load_pattern(preset, bpm, bars, seed, humanize)
    try:
        path = pattern.export_midi(out)
    except Exception as exc:
        raise CLIError(str(exc), ExitCode.ERROR) from exc
    notes = len(pattern.events())
    return CommandResult(
        data={
            "out": str(path),
            "notes": notes,
            "bpm": pattern.bpm,
            "bars": pattern.bars,
        },
        human=f"Wrote {path} ({notes} notes, {pattern.bpm:g} BPM, {pattern.bars} bars)",
        artifacts=[str(path)],
    )


def rhythm_render_impl(
    out: Path,
    *,
    preset: str = "bedroom_pop",
    bpm: float | None = None,
    bars: int | None = None,
    seed: int = 0,
    humanize: bool = True,
    sample_rate: int | None = None,
    force: bool = False,
) -> CommandResult:
    pattern = _load_pattern(preset, bpm, bars, seed, humanize)
    buf = pattern.render(sample_rate=sample_rate) if sample_rate else pattern.render()
    write_buffer(buf, out, force=force)
    return CommandResult(
        data={"out": str(out), **buf.info()},
        human=f"Wrote {out} ({buf.duration:.3f}s, {buf.sample_rate} Hz)",
        artifacts=[str(out)],
    )


def rhythm_audition_impl(
    *,
    preset: str = "bedroom_pop",
    out: Path | None = None,
    bpm: float | None = None,
    bars: int | None = None,
    seed: int = 0,
    sample_rate: int | None = None,
) -> CommandResult:
    name = preset.replace("-", "_")
    target = out or Path("out") / f"audition_{name}.wav"
    pattern = _load_pattern(preset, bpm, bars, seed, True)
    buf = pattern.render(sample_rate=sample_rate) if sample_rate else pattern.render()
    write_buffer(buf, target)
    return CommandResult(
        data={"out": str(target), "sample_rate": buf.sample_rate},
        human=f"Wrote {target}",
        artifacts=[str(target)],
    )


@preset_app.command("list")
def rhythm_preset_list(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List built-in drum pattern presets."""
    run_command("rhythm preset list", rhythm_preset_list_impl, fmt=fmt, as_json=as_json)


@preset_app.command("inspect")
def rhythm_preset_inspect(
    name: Annotated[str, typer.Argument(help="Preset name, e.g. pop_ballad.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect a preset's tempo, grid and event list."""
    run_command(
        "rhythm preset inspect",
        lambda: rhythm_preset_inspect_impl(name),
        fmt=fmt,
        as_json=as_json,
    )


@rhythm_app.command("export-midi")
def rhythm_export_midi(
    preset_arg: Annotated[
        str | None, typer.Argument(metavar="PRESET", help="Preset name (default bedroom_pop).")
    ] = None,
    out: OutputOption = Path("drums.mid"),
    preset_opt: Annotated[
        str | None, typer.Option("--preset", "--style", help="Pattern preset name.")
    ] = None,
    bpm: BpmOption = None,
    bars: BarsOption = None,
    seed: SeedOption = 0,
    humanize: Annotated[bool, typer.Option("--humanize/--no-humanize")] = True,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Export a preset drum pattern as a MIDI file."""
    preset = preset_arg or preset_opt or "bedroom_pop"
    run_command(
        "rhythm export-midi",
        lambda: rhythm_export_midi_impl(
            out, preset=preset, bpm=bpm, bars=bars, seed=seed, humanize=humanize
        ),
        fmt=fmt,
        as_json=as_json,
    )


@rhythm_app.command("render")
def rhythm_render(
    preset_arg: Annotated[
        str | None, typer.Argument(metavar="PRESET", help="Preset name (default bedroom_pop).")
    ] = None,
    out: OutputOption = Path("drums.wav"),
    preset_opt: Annotated[
        str | None, typer.Option("--preset", "--style", help="Pattern preset name.")
    ] = None,
    bpm: BpmOption = None,
    bars: BarsOption = None,
    seed: SeedOption = 0,
    humanize: Annotated[bool, typer.Option("--humanize/--no-humanize")] = True,
    sample_rate: SampleRateOption = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Render a preset drum pattern to audio with deterministic synthesis."""
    preset = preset_arg or preset_opt or "bedroom_pop"
    run_command(
        "rhythm render",
        lambda: rhythm_render_impl(
            out,
            preset=preset,
            bpm=bpm,
            bars=bars,
            seed=seed,
            humanize=humanize,
            sample_rate=sample_rate,
            force=force,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@rhythm_app.command("audition")
def rhythm_audition(
    preset_arg: Annotated[
        str | None, typer.Argument(metavar="PRESET", help="Preset name (default bedroom_pop).")
    ] = None,
    preset_opt: Annotated[
        str | None, typer.Option("--preset", "--style", help="Pattern preset name.")
    ] = None,
    out: Annotated[Path | None, typer.Option("--output", "-o", "--out")] = None,
    bpm: BpmOption = None,
    bars: BarsOption = None,
    seed: SeedOption = 0,
    sample_rate: SampleRateOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Render a preset to a quick audition WAV (default out/audition_<preset>.wav)."""
    preset = preset_arg or preset_opt or "bedroom_pop"
    run_command(
        "rhythm audition",
        lambda: rhythm_audition_impl(
            preset=preset, out=out, bpm=bpm, bars=bars, seed=seed, sample_rate=sample_rate
        ),
        fmt=fmt,
        as_json=as_json,
    )


# Deprecated aliases.
@rhythm_app.command("list", hidden=True)
def rhythm_list(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk rhythm preset list`."""
    run_command("rhythm list", rhythm_preset_list_impl, fmt=fmt, as_json=as_json, legacy=True)


@rhythm_app.command("generate", hidden=True)
def rhythm_generate(
    out: Annotated[Path, typer.Option("--out", "-o", help="Output MIDI file.")],
    style: Annotated[str, typer.Option("--style", help="Pattern preset name.")] = "bedroom_pop",
    bpm: BpmOption = None,
    bars: BarsOption = None,
    seed: SeedOption = 0,
    humanize: Annotated[bool, typer.Option("--humanize/--no-humanize")] = True,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk rhythm export-midi`."""
    run_command(
        "rhythm generate",
        lambda: rhythm_export_midi_impl(
            out, preset=style, bpm=bpm, bars=bars, seed=seed, humanize=humanize
        ),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )
