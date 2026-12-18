"""`tk master` commands: loudness analysis, normalization, limiting and checks."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from ..context import audio_result, load_buffer, run_command, write_buffer
from ..errors import ExitCode
from ..options import ForceOption, InputFile, JsonFlag, OutputFormat, OutputOption
from ..output import CommandResult

if TYPE_CHECKING:
    from ...core import AudioBuffer

master_app = typer.Typer(no_args_is_help=True, help="Mastering and loudness delivery checks.")


def _analyze_lines(report: dict[str, Any]) -> list[str]:
    return [
        f"lufs: {report['lufs']:.2f}",
        f"peak_db: {report['peak_db']:.2f}",
        f"true_peak_db: {report['true_peak_db']:.2f}",
        f"clipping: {report['clipping']}",
    ]


def master_analyze_impl(path: Path, *, check_clipping: bool = False) -> CommandResult:
    from ...mastering import analyze_master

    buf = load_buffer(path)
    report = analyze_master(buf)
    exit_code = int(ExitCode.VALIDATION) if check_clipping and report["clipping"] else 0
    return CommandResult(
        data={"path": str(path), **report},
        human=_analyze_lines(report),
        legacy_data=report,
        exit_code=exit_code,
    )


def master_check_impl(path: Path, ceiling_db: float = -1.0) -> CommandResult:
    from ...mastering import analyze_master

    buf = load_buffer(path)
    report = analyze_master(buf)
    issues: list[dict[str, Any]] = []
    if report["clipping"]:
        issues.append(
            {
                "code": "CLIPPING",
                "severity": "error",
                "message": "sample peak exceeds full scale",
            }
        )
    if report["true_peak_db"] > ceiling_db:
        issues.append(
            {
                "code": "TRUE_PEAK_EXCEEDED",
                "severity": "error",
                "message": f"true peak {report['true_peak_db']:.2f} dBFS > {ceiling_db:.2f} dBFS",
            }
        )
    ok = not issues
    human = [*_analyze_lines(report), "OK" if ok else "FAILED"]
    human.extend(f"  - {issue['message']}" for issue in issues)
    return CommandResult(
        data={
            "path": str(path),
            **report,
            "ok": ok,
            "issues": issues,
            "ceiling_db": ceiling_db,
        },
        human=human,
        warnings=[issue["message"] for issue in issues],
        status="ok" if ok else "failed",
        exit_code=0 if ok else int(ExitCode.VALIDATION),
    )


def master_normalize_impl(
    path: Path,
    out: Path,
    *,
    target_lufs: float = -14.0,
    true_peak_limit_db: float | None = None,
    force: bool = False,
) -> CommandResult:
    from ...mastering import master, normalize_loudness, true_peak_db

    buf = load_buffer(path)
    if true_peak_limit_db is not None:
        result: AudioBuffer = master(buf, target_lufs=target_lufs, ceiling_db=true_peak_limit_db)
    else:
        result = normalize_loudness(buf, target_lufs=target_lufs)
    write_buffer(result, out, path, force=force)
    return audio_result(
        result,
        out,
        extra={
            "source": str(path),
            "target_lufs": target_lufs,
            "true_peak_db": round(true_peak_db(result), 2),
        },
    )


def master_limit_impl(
    path: Path, out: Path, ceiling_db: float = -1.0, *, force: bool = False
) -> CommandResult:
    from ...mastering import limit_peak, true_peak_db

    result = limit_peak(load_buffer(path), ceiling_db=ceiling_db)
    write_buffer(result, out, path, force=force)
    return audio_result(
        result,
        out,
        extra={
            "source": str(path),
            "ceiling_db": ceiling_db,
            "true_peak_db": round(true_peak_db(result), 2),
        },
    )


def master_render_impl(
    path: Path,
    out: Path,
    *,
    target_lufs: float = -14.0,
    ceiling_db: float = -1.0,
    force: bool = False,
) -> CommandResult:
    from ...mastering import master, true_peak_db

    result = master(load_buffer(path), target_lufs=target_lufs, ceiling_db=ceiling_db)
    write_buffer(result, out, path, force=force)
    return audio_result(
        result,
        out,
        extra={
            "source": str(path),
            "target_lufs": target_lufs,
            "ceiling_db": ceiling_db,
            "true_peak_db": round(true_peak_db(result), 2),
        },
    )


@master_app.command("analyze")
def master_analyze(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Report LUFS, sample peak, true peak and clipping (analysis only)."""
    run_command(
        "master analyze",
        lambda: master_analyze_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@master_app.command("check")
def master_check(
    path: InputFile,
    ceiling_db: Annotated[
        float,
        typer.Option("--true-peak-db", "--ceiling-db", help="True-peak ceiling in dBFS."),
    ] = -1.0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Check a master for clipping and true-peak ceiling compliance."""
    run_command(
        "master check",
        lambda: master_check_impl(path, ceiling_db=ceiling_db),
        fmt=fmt,
        as_json=as_json,
    )


@master_app.command("normalize")
def master_normalize(
    path: InputFile,
    out: OutputOption,
    target_lufs: Annotated[
        float, typer.Option("--target-lufs", help="Target integrated loudness (LUFS).")
    ] = -14.0,
    true_peak_limit: Annotated[
        float | None,
        typer.Option("--true-peak-db", help="Optional true-peak ceiling in dBFS."),
    ] = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Normalize loudness (optionally with a true-peak ceiling)."""
    run_command(
        "master normalize",
        lambda: master_normalize_impl(
            path,
            out,
            target_lufs=target_lufs,
            true_peak_limit_db=true_peak_limit,
            force=force,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@master_app.command("limit")
def master_limit(
    path: InputFile,
    out: OutputOption,
    ceiling_db: Annotated[
        float, typer.Option("--ceiling-db", "--true-peak-db", help="Peak ceiling in dBFS.")
    ] = -1.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Attenuate peaks above a ceiling in dBFS."""
    run_command(
        "master limit",
        lambda: master_limit_impl(path, out, ceiling_db=ceiling_db, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@master_app.command("render")
def master_render(
    path: InputFile,
    out: OutputOption,
    target_lufs: Annotated[
        float, typer.Option("--target-lufs", help="Target integrated loudness (LUFS).")
    ] = -14.0,
    ceiling_db: Annotated[
        float,
        typer.Option("--ceiling-db", "--true-peak-db", help="Peak ceiling in dBFS."),
    ] = -1.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Normalize to a LUFS target and limit to a ceiling in one pass."""
    run_command(
        "master render",
        lambda: master_render_impl(
            path,
            out,
            target_lufs=target_lufs,
            ceiling_db=ceiling_db,
            force=force,
        ),
        fmt=fmt,
        as_json=as_json,
    )
