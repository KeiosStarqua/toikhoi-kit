"""`tk synth` commands: deterministic offline synthesis."""

from __future__ import annotations

from typing import Annotated

import typer

from ..context import audio_result, run_command, write_buffer
from ..errors import require_path
from ..options import (
    DurationSecOption,
    ForceOption,
    JsonFlag,
    OutputFormat,
    OutputOption,
    SeedOption,
)
from ..output import CommandResult

synth_app = typer.Typer(no_args_is_help=True, help="Deterministic offline synthesis.")

_WAVEFORMS = ("sine", "saw", "square")


@synth_app.command("tone")
def synth_tone(
    out: OutputOption,
    waveform: Annotated[str, typer.Option("--waveform", help="sine | saw | square.")] = "sine",
    frequency_hz: Annotated[
        float, typer.Option("--frequency-hz", min=0.0, help="Frequency in Hz.")
    ] = 440.0,
    duration_sec: DurationSecOption = 1.0,
    sample_rate: Annotated[int, typer.Option("--sample-rate", min=1)] = 48000,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Generate a raw oscillator tone."""
    from ...synthesis import saw, sine, square

    makers = {"sine": sine, "saw": saw, "square": square}
    if waveform not in makers:
        raise typer.BadParameter("--waveform must be one of: sine, saw, square")
    buf = makers[waveform](frequency_hz, duration_sec, sample_rate)
    write_buffer(buf, out, force=force)
    run_command(
        "synth tone",
        lambda: audio_result(
            buf,
            out,
            extra={
                "waveform": waveform,
                "frequency_hz": frequency_hz,
                "duration_sec": duration_sec,
            },
        ),
        fmt=fmt,
        as_json=as_json,
    )


@synth_app.command("note")
def synth_note_cli(
    out: OutputOption,
    frequency_hz: Annotated[
        float, typer.Option("--frequency-hz", min=0.0, help="Frequency in Hz.")
    ] = 440.0,
    duration_sec: DurationSecOption = 1.0,
    waveform: Annotated[
        str, typer.Option("--waveform", help="sine | saw | square | noise.")
    ] = "sine",
    sample_rate: Annotated[int, typer.Option("--sample-rate", min=1)] = 48000,
    velocity: Annotated[int, typer.Option("--velocity", min=0, max=127)] = 100,
    attack_ms: Annotated[float, typer.Option("--attack-ms", min=0.0)] = 5.0,
    decay_ms: Annotated[float, typer.Option("--decay-ms", min=0.0)] = 100.0,
    sustain: Annotated[float, typer.Option("--sustain", min=0.0, max=1.0)] = 0.7,
    release_ms: Annotated[float, typer.Option("--release-ms", min=0.0)] = 50.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Render one enveloped synth note."""
    if waveform not in (*_WAVEFORMS, "noise"):
        raise typer.BadParameter("--waveform must be one of: sine, saw, square, noise")

    def impl() -> CommandResult:
        from ...synthesis import synth_note

        buf = synth_note(
            frequency_hz,
            duration_sec,
            waveform=waveform,
            sample_rate=sample_rate,
            attack_ms=attack_ms,
            decay_ms=decay_ms,
            sustain=sustain,
            release_ms=release_ms,
            velocity=velocity,
        )
        write_buffer(buf, out, force=force)
        return audio_result(
            buf,
            out,
            extra={
                "waveform": waveform,
                "frequency_hz": frequency_hz,
                "duration_sec": duration_sec,
                "velocity": velocity,
            },
        )

    run_command("synth note", impl, fmt=fmt, as_json=as_json)


@synth_app.command("noise")
def synth_noise(
    out: OutputOption,
    duration_sec: DurationSecOption = 1.0,
    sample_rate: Annotated[int, typer.Option("--sample-rate", min=1)] = 48000,
    seed: SeedOption = 0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Generate deterministic white noise."""
    from ...synthesis import noise

    buf = noise(duration_sec, sample_rate=sample_rate, seed=seed)
    write_buffer(buf, out, force=force)
    run_command(
        "synth noise",
        lambda: audio_result(buf, out, extra={"duration_sec": duration_sec, "seed": seed}),
        fmt=fmt,
        as_json=as_json,
    )


@synth_app.command("drum-hit")
def synth_drum_hit(
    out: OutputOption,
    kind: Annotated[
        str,
        typer.Option(
            "--instrument",
            "--kind",
            help="Drum hit name (kick, snare, clap, hihat, open_hat, crash, ride, tom_*, rim).",
        ),
    ],
    velocity: Annotated[int, typer.Option("--velocity", min=0, max=127)] = 100,
    sample_rate: Annotated[int, typer.Option("--sample-rate", min=1)] = 48000,
    seed: SeedOption = 0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Render one deterministic synthesized drum one-shot."""

    def impl() -> CommandResult:
        from ...synthesis import drum_hit

        buf = drum_hit(kind, sample_rate=sample_rate, velocity=velocity, seed=seed)
        write_buffer(buf, out, force=force)
        return audio_result(
            buf,
            out,
            extra={"instrument": kind, "velocity": velocity, "seed": seed},
        )

    run_command("synth drum-hit", impl, fmt=fmt, as_json=as_json)


# Keep require_path referenced for future input-based synth commands.
_ = require_path
