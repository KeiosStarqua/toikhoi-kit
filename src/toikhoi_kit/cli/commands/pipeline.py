"""`tk pipeline` commands: cached production pipeline validation, planning and runs."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import ForceOption, InputFile, JsonFlag, OutputFormat
from ..output import CommandResult

pipeline_app = typer.Typer(no_args_is_help=True, help="Cached production pipeline.")


def pipeline_validate_impl(config: Path) -> CommandResult:
    from ...pipeline import load_pipeline_config

    require_path(config)
    try:
        cfg = load_pipeline_config(config)
    except Exception as exc:  # noqa: BLE001
        return CommandResult(
            data={"ok": False, "issues": [str(exc)]},
            human=[f"INVALID  {config}", f"  - {exc}"],
            warnings=[str(exc)],
            status="failed",
            exit_code=int(ExitCode.VALIDATION),
        )
    return CommandResult(
        data={"ok": True, "keys": sorted(cfg.keys())},
        human=[f"OK  {config} (keys: {', '.join(sorted(cfg.keys()))})"],
    )


def pipeline_plan_impl(config: Path) -> CommandResult:
    from ...pipeline import default_stages, load_pipeline_config

    require_path(config)
    try:
        cfg = load_pipeline_config(config)
    except Exception as exc:
        raise CLIError(f"invalid pipeline config: {exc}", ExitCode.VALIDATION) from exc
    stages: list[dict[str, Any]] = []
    for stage in default_stages():
        enabled = all(key in cfg for key in stage.required)
        stages.append(
            {
                "name": stage.name,
                "enabled": enabled,
                "required": list(stage.required),
                "depends_on": list(stage.depends_on),
                "config_keys": list(stage.config_keys) if stage.config_keys else None,
            }
        )
    data = {
        "config": str(config),
        "workdir": str(cfg.get("workdir", "out")),
        "seed": int(cfg.get("seed", 0)),
        "stages": stages,
    }
    human = [
        f"{stage['name']}: {'enabled' if stage['enabled'] else 'skipped'} "
        f"(requires: {', '.join(stage['required']) or 'none'})"
        for stage in stages
    ]
    return CommandResult(data=data, human=human)


def pipeline_run_impl(
    config: Path,
    *,
    workdir: Path | None = None,
    force: bool = False,
    only: list[str] | None = None,
) -> CommandResult:
    from ...pipeline import run_pipeline

    require_path(config)
    try:
        results = run_pipeline(config, workdir=workdir, force=force, only=only)
    except Exception as exc:
        raise CLIError(f"pipeline failed: {exc}", ExitCode.ERROR) from exc
    payload = [
        {
            "name": r.name,
            "status": r.status,
            "key": r.key,
            "result": r.result,
            "error": r.error,
        }
        for r in results
    ]
    human: list[str] = []
    for r in results:
        human.append(f"[{r.status}] {r.name} ({r.key})")
        if r.error:
            human.append(f"  error: {r.error}")
    failed = any(r.status == "failed" for r in results)
    artifacts: list[str] = []
    for r in results:
        if isinstance(r.result, dict):
            for key in ("audio", "report"):
                value = r.result.get(key)
                if isinstance(value, str):
                    artifacts.append(value)
    return CommandResult(
        data=payload,
        human=human,
        artifacts=artifacts,
        status="failed" if failed else "ok",
        exit_code=int(ExitCode.ERROR) if failed else 0,
    )


@pipeline_app.command("validate")
def pipeline_validate(
    config: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Validate a pipeline YAML/JSON config."""
    run_command(
        "pipeline validate",
        lambda: pipeline_validate_impl(config),
        fmt=fmt,
        as_json=as_json,
    )


@pipeline_app.command("plan")
def pipeline_plan(
    config: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show which built-in stages a pipeline config enables."""
    run_command(
        "pipeline plan",
        lambda: pipeline_plan_impl(config),
        fmt=fmt,
        as_json=as_json,
    )


@pipeline_app.command("run")
def pipeline_run(
    config: InputFile,
    workdir: Annotated[Path | None, typer.Option("--workdir")] = None,
    force: ForceOption = False,
    only: Annotated[
        list[str] | None, typer.Option("--only", help="Run only named stage(s).")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Run the configured production stages with stage-level caching."""
    run_command(
        "pipeline run",
        lambda: pipeline_run_impl(config, workdir=workdir, force=force, only=only),
        fmt=fmt,
        as_json=as_json,
    )
