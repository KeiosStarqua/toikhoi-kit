"""`tk dsp` commands: signal processing effects and YAML effect chains."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

if TYPE_CHECKING:
    from ...core import AudioBuffer
    from ...dsp import (
        BandPass,
        Chain,
        Chorus,
        Compressor,
        Delay,
        Gain,
        Gate,
        HighPass,
        Limiter,
        LowPass,
        Notch,
        Reverb,
        Saturator,
        chorus,
        compress,
        delay,
        gate,
        highpass,
        limit,
        lowpass,
        pan,
        pitch_shift,
        reverb,
        saturate,
        stereo_width,
        time_stretch,
    )

_DSP_SDK = (
    "BandPass",
    "Chain",
    "Chorus",
    "Compressor",
    "Delay",
    "Gain",
    "Gate",
    "HighPass",
    "Limiter",
    "LowPass",
    "Notch",
    "Reverb",
    "Saturator",
    "chorus",
    "compress",
    "delay",
    "gate",
    "highpass",
    "limit",
    "lowpass",
    "pan",
    "pitch_shift",
    "reverb",
    "saturate",
    "stereo_width",
    "time_stretch",
)


def _ensure_sdk() -> None:
    """Import the DSP SDK on demand so `tk dsp --help` stays light."""
    if all(name in globals() for name in _DSP_SDK):
        return
    from ... import dsp as sdk

    globals().update({name: getattr(sdk, name) for name in _DSP_SDK})


from ..context import (
    audio_result,
    load_buffer,
    load_yaml_json,
    run_command,
    write_buffer,
)
from ..errors import CLIError, ExitCode, require_path
from ..options import (
    ConfigOption,
    ForceOption,
    InputFile,
    JsonFlag,
    OutputFormat,
    OutputOption,
    SeedOption,
)
from ..output import CommandResult

dsp_app = typer.Typer(no_args_is_help=True, help="Digital signal processing.")
chain_app = typer.Typer(no_args_is_help=True, help="YAML DSP effect chains.")
dsp_app.add_typer(chain_app, name="chain")


def _process_impl(
    path: Path,
    out: Path,
    processor: Callable[[AudioBuffer], AudioBuffer],
    *,
    force: bool = False,
    extra: dict[str, Any] | None = None,
) -> CommandResult:
    _ensure_sdk()
    buf = load_buffer(path)
    result = processor(buf)
    write_buffer(result, out, path, force=force)
    return audio_result(result, out, extra={"source": str(path), **(extra or {})})


# ---------------------------------------------------------------------------
# Effects
# ---------------------------------------------------------------------------
@dsp_app.command("gain")
def dsp_gain(
    path: InputFile,
    out: OutputOption,
    gain_db: Annotated[float, typer.Option("--gain-db", help="Gain in dB.")] = 0.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply a static gain in dB."""
    run_command(
        "dsp gain",
        lambda: _process_impl(
            path, out, lambda b: b.with_gain(gain_db), force=force, extra={"gain_db": gain_db}
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("compress")
def dsp_compress(
    path: InputFile,
    out: OutputOption,
    threshold_db: Annotated[float, typer.Option("--threshold-db")] = -18.0,
    ratio: Annotated[float, typer.Option("--ratio", min=1.0)] = 3.0,
    attack_ms: Annotated[float, typer.Option("--attack-ms", min=0.0)] = 15.0,
    release_ms: Annotated[float, typer.Option("--release-ms", min=0.0)] = 120.0,
    makeup_db: Annotated[float, typer.Option("--makeup-db")] = 0.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Compress an audio file."""
    run_command(
        "dsp compress",
        lambda: _process_impl(
            path,
            out,
            lambda b: compress(
                b,
                threshold_db=threshold_db,
                ratio=ratio,
                attack_ms=attack_ms,
                release_ms=release_ms,
                makeup_db=makeup_db,
            ),
            force=force,
            extra={
                "threshold_db": threshold_db,
                "ratio": ratio,
                "attack_ms": attack_ms,
                "release_ms": release_ms,
                "makeup_db": makeup_db,
            },
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("limit")
def dsp_limit(
    path: InputFile,
    out: OutputOption,
    ceiling_db: Annotated[float, typer.Option("--ceiling-db", "--threshold-db")] = -1.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Hard-limit sample peaks to a ceiling in dBFS."""
    run_command(
        "dsp limit",
        lambda: _process_impl(
            path,
            out,
            lambda b: limit(b, ceiling_db=ceiling_db),
            force=force,
            extra={"ceiling_db": ceiling_db},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("gate")
def dsp_gate(
    path: InputFile,
    out: OutputOption,
    threshold_db: Annotated[float, typer.Option("--threshold-db")] = -45.0,
    ratio: Annotated[float, typer.Option("--ratio", min=1.0)] = 4.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply a noise gate/downward expander."""
    run_command(
        "dsp gate",
        lambda: _process_impl(
            path,
            out,
            lambda b: gate(b, threshold_db=threshold_db, ratio=ratio),
            force=force,
            extra={"threshold_db": threshold_db, "ratio": ratio},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("filter")
def dsp_filter(
    path: InputFile,
    out: OutputOption,
    highpass_hz: Annotated[
        float | None, typer.Option("--highpass-hz", "--highpass", help="High-pass cutoff in Hz.")
    ] = None,
    lowpass_hz: Annotated[
        float | None, typer.Option("--lowpass-hz", "--lowpass", help="Low-pass cutoff in Hz.")
    ] = None,
    order: Annotated[int, typer.Option("--order", min=1, max=8)] = 4,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply a high-pass and/or low-pass filter."""
    if highpass_hz is None and lowpass_hz is None:
        raise typer.BadParameter("provide --highpass-hz and/or --lowpass-hz")

    def process(buf: AudioBuffer) -> AudioBuffer:
        result = buf
        if highpass_hz is not None:
            result = highpass(result, highpass_hz, order=order)
        if lowpass_hz is not None:
            result = lowpass(result, lowpass_hz, order=order)
        return result

    run_command(
        "dsp filter",
        lambda: _process_impl(
            path,
            out,
            process,
            force=force,
            extra={
                "highpass_hz": highpass_hz,
                "lowpass_hz": lowpass_hz,
                "order": order,
            },
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("saturate")
def dsp_saturate(
    path: InputFile,
    out: OutputOption,
    drive_db: Annotated[float, typer.Option("--drive-db")] = 6.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply deterministic tanh saturation."""
    run_command(
        "dsp saturate",
        lambda: _process_impl(
            path,
            out,
            lambda b: saturate(b, drive_db=drive_db),
            force=force,
            extra={"drive_db": drive_db},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("reverb")
def dsp_reverb(
    path: InputFile,
    out: OutputOption,
    wet: Annotated[float, typer.Option("--wet", min=0.0, max=1.0)] = 0.2,
    room: Annotated[float, typer.Option("--room", min=0.0, max=1.0)] = 0.5,
    damping: Annotated[float, typer.Option("--damping", min=0.0, max=1.0)] = 0.5,
    seed: SeedOption = 0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply seeded convolution reverb."""
    run_command(
        "dsp reverb",
        lambda: _process_impl(
            path,
            out,
            lambda b: reverb(b, wet=wet, room=room, damping=damping, seed=seed),
            force=force,
            extra={"wet": wet, "room": room, "damping": damping, "seed": seed},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("delay")
def dsp_delay(
    path: InputFile,
    out: OutputOption,
    time_ms: Annotated[float, typer.Option("--time-ms", "--delay-ms", min=0.1)] = 250.0,
    feedback: Annotated[float, typer.Option("--feedback", min=0.0, max=0.999)] = 0.3,
    mix: Annotated[float, typer.Option("--mix", min=0.0, max=1.0)] = 0.25,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply feedback delay."""
    run_command(
        "dsp delay",
        lambda: _process_impl(
            path,
            out,
            lambda b: delay(b, time_s=time_ms / 1000.0, feedback=feedback, mix=mix),
            force=force,
            extra={"time_ms": time_ms, "feedback": feedback, "mix": mix},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("chorus")
def dsp_chorus(
    path: InputFile,
    out: OutputOption,
    depth: Annotated[float, typer.Option("--depth", min=0.0, max=1.0)] = 0.5,
    rate_hz: Annotated[float, typer.Option("--rate-hz", min=0.0)] = 0.5,
    mix: Annotated[float, typer.Option("--mix", min=0.0, max=1.0)] = 0.3,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply modulated-delay chorus."""
    run_command(
        "dsp chorus",
        lambda: _process_impl(
            path,
            out,
            lambda b: chorus(b, depth=depth, rate_hz=rate_hz, mix=mix),
            force=force,
            extra={"depth": depth, "rate_hz": rate_hz, "mix": mix},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("pan")
def dsp_pan(
    path: InputFile,
    out: OutputOption,
    pan_value: Annotated[
        float, typer.Option("--pan", min=-1.0, max=1.0, help="Pan position -1 left .. 1 right.")
    ] = 0.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Pan mono audio or balance stereo audio."""
    run_command(
        "dsp pan",
        lambda: _process_impl(
            path, out, lambda b: pan(b, pan=pan_value), force=force, extra={"pan": pan_value}
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("stereo-width")
def dsp_stereo_width(
    path: InputFile,
    out: OutputOption,
    width: Annotated[float, typer.Option("--width", min=0.0)] = 1.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Scale stereo side content (0 mono, 1 unchanged, >1 wider)."""
    run_command(
        "dsp stereo-width",
        lambda: _process_impl(
            path,
            out,
            lambda b: stereo_width(b, width=width),
            force=force,
            extra={"width": width},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("pitch-shift")
def dsp_pitch_shift(
    path: InputFile,
    out: OutputOption,
    semitones: Annotated[
        float, typer.Option("--semitones", help="Pitch shift in semitones.")
    ] = 0.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Shift pitch by semitones while preserving length."""
    run_command(
        "dsp pitch-shift",
        lambda: _process_impl(
            path,
            out,
            lambda b: pitch_shift(b, semitones=semitones),
            force=force,
            extra={"semitones": semitones},
        ),
        fmt=fmt,
        as_json=as_json,
    )


@dsp_app.command("time-stretch")
def dsp_time_stretch(
    path: InputFile,
    out: OutputOption,
    rate: Annotated[
        float, typer.Option("--rate", min=0.01, help="Rate >1 faster, <1 slower.")
    ] = 1.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Change duration without changing pitch."""
    run_command(
        "dsp time-stretch",
        lambda: _process_impl(
            path,
            out,
            lambda b: time_stretch(b, rate=rate),
            force=force,
            extra={"rate": rate},
        ),
        fmt=fmt,
        as_json=as_json,
    )


# ---------------------------------------------------------------------------
# Effect chains
# ---------------------------------------------------------------------------
_CHAIN_KEYS: dict[str, set[str]] = {
    "gain": {"db"},
    "highpass": {"hz", "order"},
    "lowpass": {"hz", "order"},
    "bandpass": {"low_hz", "high_hz", "order"},
    "notch": {"hz", "q"},
    "compressor": {"threshold_db", "ratio", "attack_ms", "release_ms", "makeup_db"},
    "limiter": {"ceiling_db"},
    "gate": {"threshold_db", "ratio"},
    "reverb": {"wet", "room", "damping", "seed"},
    "delay": {"time_ms", "time_s", "feedback", "mix"},
    "chorus": {"depth", "rate_hz", "mix"},
    "saturator": {"drive_db"},
}
_CHAIN_REQUIRED: dict[str, set[str]] = {
    "highpass": {"hz"},
    "lowpass": {"hz"},
    "bandpass": {"low_hz", "high_hz"},
    "notch": {"hz"},
}


def _build_effect(item: Any, index: int) -> tuple[Any, dict[str, Any]]:
    _ensure_sdk()
    where = f"chain[{index}]"
    if not isinstance(item, dict):
        raise TypeError(f"{where} must be a mapping")
    kind = item.get("type")
    if not isinstance(kind, str) or kind not in _CHAIN_KEYS:
        known = ", ".join(sorted(_CHAIN_KEYS))
        raise ValueError(f"{where}: unknown effect type {kind!r} (expected one of: {known})")
    allowed = _CHAIN_KEYS[kind]
    params = {key: value for key, value in item.items() if key != "type"}
    unknown = set(params) - allowed
    if unknown:
        raise ValueError(f"{where} ({kind}): unknown parameter(s): {', '.join(sorted(unknown))}")
    missing = _CHAIN_REQUIRED.get(kind, set()) - set(params)
    if missing:
        raise ValueError(
            f"{where} ({kind}): missing required parameter(s): {', '.join(sorted(missing))}"
        )
    if kind == "delay" and "time_ms" in params and "time_s" in params:
        raise ValueError(f"{where} (delay): use either time_ms or time_s, not both")
    if kind == "delay" and "time_ms" not in params and "time_s" not in params:
        raise ValueError(f"{where} (delay): missing required parameter time_ms or time_s")

    effect: Any
    if kind == "gain":
        effect = Gain(float(params.get("db", 0.0)))
    elif kind == "highpass":
        effect = HighPass(float(params["hz"]), int(params.get("order", 4)))
    elif kind == "lowpass":
        effect = LowPass(float(params["hz"]), int(params.get("order", 4)))
    elif kind == "bandpass":
        effect = BandPass(
            float(params["low_hz"]), float(params["high_hz"]), int(params.get("order", 4))
        )
    elif kind == "notch":
        effect = Notch(float(params["hz"]), float(params.get("q", 30.0)))
    elif kind == "compressor":
        effect = Compressor(
            threshold_db=float(params.get("threshold_db", -18.0)),
            ratio=float(params.get("ratio", 3.0)),
            attack_ms=float(params.get("attack_ms", 15.0)),
            release_ms=float(params.get("release_ms", 120.0)),
            makeup_db=float(params.get("makeup_db", 0.0)),
        )
    elif kind == "limiter":
        effect = Limiter(float(params.get("ceiling_db", -1.0)))
    elif kind == "gate":
        effect = Gate(float(params.get("threshold_db", -45.0)), float(params.get("ratio", 4.0)))
    elif kind == "reverb":
        effect = Reverb(
            wet=float(params.get("wet", 0.2)),
            room=float(params.get("room", 0.5)),
            damping=float(params.get("damping", 0.5)),
            seed=int(params.get("seed", 0)),
        )
    elif kind == "delay":
        time_s = (
            float(params["time_s"]) if "time_s" in params else float(params["time_ms"]) / 1000.0
        )
        effect = Delay(
            time_s=time_s,
            feedback=float(params.get("feedback", 0.3)),
            mix=float(params.get("mix", 0.25)),
        )
    elif kind == "chorus":
        effect = Chorus(
            depth=float(params.get("depth", 0.5)),
            rate_hz=float(params.get("rate_hz", 0.5)),
            mix=float(params.get("mix", 0.3)),
        )
    else:
        effect = Saturator(float(params.get("drive_db", 6.0)))
    return effect, {"type": kind, **params}


def _validate_chain_file(config: Path) -> tuple[bool, list[str], list[Any], list[dict[str, Any]]]:
    _ensure_sdk()
    require_path(config)
    try:
        raw = load_yaml_json(config)
    except CLIError as exc:
        return False, [exc.message], [], []
    if isinstance(raw, dict):
        entries = raw.get("chain")
    else:
        entries = raw
    if not isinstance(entries, list):
        return False, ["chain config must be a YAML list or a mapping with 'chain'"], [], []
    effects: list[Any] = []
    normalized: list[dict[str, Any]] = []
    issues: list[str] = []
    for index, item in enumerate(entries, start=1):
        try:
            effect, params = _build_effect(item, index)
        except (TypeError, ValueError) as exc:
            issues.append(str(exc))
            continue
        effects.append(effect)
        normalized.append(params)
    return not issues, issues, effects, normalized


@chain_app.command("validate")
def dsp_chain_validate(
    config: ConfigOption,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate a YAML DSP effect chain."""

    def impl() -> CommandResult:
        ok, issues, _effects, normalized = _validate_chain_file(config)
        human = (
            [f"OK  {config} ({len(normalized)} effect(s))"]
            if ok
            else [f"INVALID  {config}", *[f"  - {issue}" for issue in issues]]
        )
        return CommandResult(
            data={"valid": ok, "issues": issues, "effects": normalized},
            human=human,
            status="ok" if ok else "failed",
            exit_code=0 if ok else int(ExitCode.VALIDATION),
        )

    run_command("dsp chain validate", impl, fmt=fmt, as_json=as_json)


@chain_app.command("apply")
def dsp_chain_apply(
    path: InputFile,
    out: OutputOption,
    config: ConfigOption,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply a YAML DSP effect chain to an audio file."""

    def impl() -> CommandResult:
        ok, issues, effects, normalized = _validate_chain_file(config)
        if not ok:
            raise CLIError("invalid DSP chain: " + "; ".join(issues), ExitCode.VALIDATION)
        return _process_impl(
            path,
            out,
            lambda b: Chain(effects).process(b),
            force=force,
            extra={"config": str(config), "effects": normalized},
        )

    run_command("dsp chain apply", impl, fmt=fmt, as_json=as_json)


@dsp_app.command("spectrogram", hidden=True)
def dsp_spectrogram_legacy(
    path: Annotated[Path, typer.Argument(help="Audio file.")],
    out: Annotated[Path, typer.Option("--out", "-o", help="Output PNG/SVG path.")],
    n_fft: Annotated[int, typer.Option("--n-fft")] = 2048,
    hop: Annotated[int, typer.Option("--hop")] = 512,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk audio spectrogram`."""

    def impl():
        from .audio import audio_spectrogram_impl

        result = audio_spectrogram_impl(path, out, n_fft=n_fft, hop_length=hop)
        result.legacy_data = {"out": str(out)}
        return result

    run_command("dsp spectrogram", impl, fmt=fmt, as_json=as_json, legacy=True)
