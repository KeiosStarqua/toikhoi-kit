"""`tk mix` commands: gain staging, sidechain ducking, automation and mixdowns."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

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
    OutputDir,
    OutputFormat,
    OutputOption,
)
from ..output import CommandResult

if TYPE_CHECKING:
    from ...core import AudioBuffer

mix_app = typer.Typer(no_args_is_help=True, help="Mixing, routing and automation.")
automation_app = typer.Typer(no_args_is_help=True, help="Gain automation chains.")
mix_app.add_typer(automation_app, name="automation")


def _load_tracks(files: list[Path]) -> dict[str, AudioBuffer]:
    if not files:
        raise CLIError("provide at least one audio track", ExitCode.USAGE)
    tracks: dict[str, AudioBuffer] = {}
    for path in files:
        name = path.stem
        if name in tracks:
            raise CLIError(
                f"duplicate track stem {name!r}; rename inputs so stems are unique",
                ExitCode.USAGE,
            )
        tracks[name] = load_buffer(path)
    return tracks


def mix_gain_stage_impl(files: list[Path], target_rms_db: float = -18.0) -> CommandResult:
    from ...mixing import gain_stage

    tracks = _load_tracks(files)
    gains = gain_stage(tracks, target_rms_db=target_rms_db)
    return CommandResult(
        data=gains,
        human=[f"{name}: {db:+.2f} dB" for name, db in gains.items()],
    )


def mix_analyze_impl(files: list[Path]) -> CommandResult:
    from ...mixing import analyze_mix

    tracks = _load_tracks(files)
    data = analyze_mix(tracks)
    human = [
        f"{name}: rms={stats['rms_db']:.2f} dB peak={stats['peak_db']:.2f} dB "
        f"lufs={stats['lufs']:.2f} duration={stats['duration']:.3f}s"
        for name, stats in data["tracks"].items()
    ]
    mix_stats = data["mix"]
    human.append(
        f"mix: rms={mix_stats['rms_db']:.2f} dB peak={mix_stats['peak_db']:.2f} dB "
        f"lufs={mix_stats['lufs']:.2f} duration={mix_stats['duration']:.3f}s"
    )
    return CommandResult(data=data, human=human)


def mix_render_impl(
    files: list[Path],
    out: Path,
    *,
    target_rms_db: float | None = None,
    force: bool = False,
) -> CommandResult:
    from ...mixing import mix_tracks

    tracks = _load_tracks(files)
    result = mix_tracks(tracks, target_rms_db=target_rms_db)
    write_buffer(result, out, force=force)
    return audio_result(
        result,
        out,
        extra={"tracks": list(tracks), "target_rms_db": target_rms_db},
    )


def mix_balance_impl(
    files: list[Path],
    out_dir: Path,
    *,
    target_rms_db: float = -18.0,
) -> CommandResult:
    from ...mixing import apply_gain_stage, gain_stage

    tracks = _load_tracks(files)
    gains = gain_stage(tracks, target_rms_db=target_rms_db)
    balanced = apply_gain_stage(tracks, target_rms_db=target_rms_db)
    outputs: dict[str, str] = {}
    for name, buf in balanced.items():
        dst = out_dir / f"{name}.wav"
        write_buffer(buf, dst)
        outputs[name] = str(dst)
    return CommandResult(
        data={"output_dir": str(out_dir), "outputs": outputs, "gains": gains},
        human=[f"{name}: {gains[name]:+.2f} dB -> {outputs[name]}" for name in gains],
        artifacts=list(outputs.values()),
    )


def mix_sidechain_impl(
    trigger: Path,
    target: Path,
    out: Path,
    *,
    depth_db: float = -6.0,
    attack_ms: float = 5.0,
    release_ms: float = 120.0,
    threshold_db: float = -30.0,
    force: bool = False,
) -> CommandResult:
    from ...mixing import sidechain_duck

    trigger_buf = load_buffer(trigger)
    target_buf = load_buffer(target)
    result = sidechain_duck(
        target_buf,
        trigger_buf,
        depth_db=depth_db,
        attack_ms=attack_ms,
        release_ms=release_ms,
        threshold_db=threshold_db,
    )
    write_buffer(result, out, target, force=force)
    return audio_result(
        result,
        out,
        extra={
            "trigger": str(trigger),
            "target": str(target),
            "depth_db": depth_db,
            "attack_ms": attack_ms,
            "release_ms": release_ms,
            "threshold_db": threshold_db,
        },
    )


def _parse_automation_config(
    config: Path,
) -> tuple[bool, list[str], str, float, list[dict[str, Any]]]:
    require_path(config)
    try:
        raw = load_yaml_json(config)
    except CLIError as exc:
        return False, [exc.message], "gain_db", 0.0, []
    if isinstance(raw, list):
        parameter = "gain_db"
        default_db = 0.0
        raw_points: Any = raw
    elif isinstance(raw, dict):
        parameter = str(raw.get("parameter", "gain_db"))
        default_db = float(raw.get("default_db", 0.0))
        raw_points = raw.get("points", raw.get("automation"))
    else:
        return False, ["automation config must be a list or a mapping"], "gain_db", 0.0, []
    issues: list[str] = []
    if parameter != "gain_db":
        issues.append(f"unknown automation parameter: {parameter!r}")
    if not isinstance(raw_points, list):
        issues.append("automation config needs a 'points' list")
        raw_points = []
    points: list[dict[str, Any]] = []
    for index, item in enumerate(raw_points, start=1):
        if isinstance(item, dict) and "time" in item and "value" in item:
            try:
                time_s = float(item["time"])
                value = float(item["value"])
            except (TypeError, ValueError) as exc:
                issues.append(f"points[{index}]: {exc}")
                continue
            points.append({"time": time_s, "value": value})
        else:
            issues.append(f"points[{index}] must be a mapping with 'time' and 'value'")
    return not issues, issues, parameter, default_db, points


def mix_automation_validate_impl(config: Path) -> CommandResult:
    ok, issues, parameter, default_db, points = _parse_automation_config(config)
    human = (
        [f"OK  {config} ({len(points)} point(s), parameter={parameter})"]
        if ok
        else [f"INVALID  {config}", *[f"  - {issue}" for issue in issues]]
    )
    return CommandResult(
        data={
            "valid": ok,
            "issues": issues,
            "parameter": parameter,
            "default_db": default_db,
            "points": points,
        },
        human=human,
        warnings=issues,
        status="ok" if ok else "failed",
        exit_code=0 if ok else int(ExitCode.VALIDATION),
    )


def mix_automation_apply_impl(
    path: Path,
    out: Path,
    config: Path,
    *,
    force: bool = False,
) -> CommandResult:
    from ...mixing import apply_automation

    ok, issues, parameter, default_db, points = _parse_automation_config(config)
    if not ok:
        raise CLIError("invalid automation config: " + "; ".join(issues), ExitCode.VALIDATION)
    buf = load_buffer(path)
    result = apply_automation(buf, points, parameter=parameter, default_db=default_db)
    write_buffer(result, out, path, force=force)
    return audio_result(
        result,
        out,
        extra={
            "source": str(path),
            "config": str(config),
            "parameter": parameter,
            "point_count": len(points),
        },
    )


@mix_app.command("gain-stage")
def mix_gain_stage(
    files: Annotated[list[Path], typer.Argument(help="Input audio tracks.")],
    target_rms_db: Annotated[
        float, typer.Option("--target-rms-db", help="Target RMS in dBFS.")
    ] = -18.0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Compute per-track gain offsets to reach a target RMS."""
    run_command(
        "mix gain-stage",
        lambda: mix_gain_stage_impl(files, target_rms_db),
        fmt=fmt,
        as_json=as_json,
    )


@mix_app.command("balance")
def mix_balance(
    files: Annotated[list[Path], typer.Argument(help="Input audio tracks.")],
    out_dir: OutputDir = Path("balanced"),
    target_rms_db: Annotated[
        float, typer.Option("--target-rms-db", help="Target RMS in dBFS.")
    ] = -18.0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply gain staging and write one balanced WAV per track."""
    run_command(
        "mix balance",
        lambda: mix_balance_impl(files, out_dir, target_rms_db=target_rms_db),
        fmt=fmt,
        as_json=as_json,
    )


@mix_app.command("analyze")
def mix_analyze(
    files: Annotated[list[Path], typer.Argument(help="Input audio tracks.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Analyze per-track and summed-mix loudness/peak statistics."""
    run_command("mix analyze", lambda: mix_analyze_impl(files), fmt=fmt, as_json=as_json)


@mix_app.command("render")
def mix_render(
    out: OutputOption,
    files: Annotated[list[Path], typer.Argument(help="Input audio tracks.")],
    target_rms_db: Annotated[
        float | None, typer.Option("--target-rms-db", help="Optional gain staging target.")
    ] = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Sum tracks to one mixdown WAV."""
    run_command(
        "mix render",
        lambda: mix_render_impl(files, out, target_rms_db=target_rms_db, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@mix_app.command("sidechain")
def mix_sidechain(
    out: Annotated[Path, typer.Option("--output", "-o", "--out", help="Output audio path.")],
    target_or_trigger: Annotated[
        Path,
        typer.Argument(help="Audio to duck (or the trigger in legacy two-positional form)."),
    ],
    second: Annotated[
        Path | None,
        typer.Argument(help="Legacy form: second file is the audio to duck."),
    ] = None,
    trigger: Annotated[
        Path | None,
        typer.Option("--trigger", help="Trigger audio (e.g. kick) for sidechain ducking."),
    ] = None,
    depth_db: Annotated[float, typer.Option("--depth-db")] = -6.0,
    attack_ms: Annotated[float, typer.Option("--attack-ms", min=0.0)] = 5.0,
    release_ms: Annotated[float, typer.Option("--release-ms", min=0.0)] = 120.0,
    threshold_db: Annotated[float, typer.Option("--threshold-db")] = -30.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Duck target audio using a trigger envelope (sidechain compression)."""
    if second is not None:
        if trigger is not None:
            raise typer.BadParameter(
                "pass either the legacy two positional files or --trigger, not both"
            )
        trigger_path = target_or_trigger
        target_path = second
    else:
        if trigger is None:
            raise typer.BadParameter(
                "provide --trigger <audio> (new form) or two positional files (legacy form)"
            )
        trigger_path = trigger
        target_path = target_or_trigger
    run_command(
        "mix sidechain",
        lambda: mix_sidechain_impl(
            trigger_path,
            target_path,
            out,
            depth_db=depth_db,
            attack_ms=attack_ms,
            release_ms=release_ms,
            threshold_db=threshold_db,
            force=force,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@automation_app.command("validate")
def mix_automation_validate(
    config: ConfigOption,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate a gain automation YAML/JSON config."""
    run_command(
        "mix automation validate",
        lambda: mix_automation_validate_impl(config),
        fmt=fmt,
        as_json=as_json,
    )


@automation_app.command("apply")
def mix_automation_apply(
    path: InputFile,
    out: OutputOption,
    config: ConfigOption,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply gain automation points from a YAML/JSON config to audio."""

    def impl() -> CommandResult:
        return mix_automation_apply_impl(path, out, config, force=force)

    run_command("mix automation apply", impl, fmt=fmt, as_json=as_json)
