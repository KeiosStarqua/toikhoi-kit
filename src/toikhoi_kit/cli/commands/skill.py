"""`tk skill` commands: bundled agent skills list/show/install."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Annotated

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode
from ..options import JsonFlag, OutputFormat
from ..output import CommandResult, fail, resolve_mode

skill_app = typer.Typer(no_args_is_help=True, help="Agent skills bundled with toikhoi-kit.")


def skill_list_impl() -> CommandResult:
    from ...skills import list_skills

    try:
        skills = list_skills()
    except Exception as exc:
        raise CLIError(str(exc), ExitCode.ERROR) from exc
    return CommandResult(
        data=[s.to_dict() for s in skills],
        human=[f"{skill.name}: {skill.description}" for skill in skills],
    )


def skill_show_impl(name: str) -> str:
    from ...skills import get_skill

    try:
        return get_skill(name).content
    except (KeyError, ValueError) as exc:
        message = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
        raise CLIError(message, ExitCode.NOT_FOUND) from exc


def skill_install_impl(
    *,
    runtime: str = "auto",
    skill: str = "*",
    agent: str | None = None,
    force: bool = False,
    cwd: Path | None = None,
    dry_run: bool = False,
    json_output: bool = False,
    legacy: bool = False,
) -> None:
    from ...skills import install_command, run_install

    root = (cwd or Path.cwd()).resolve()
    if not root.is_dir():
        raise CLIError(f"project directory does not exist: {root}", ExitCode.NOT_FOUND)
    try:
        cmd = install_command(
            runtime=runtime, skill=skill, agent=agent, force=force, json_output=json_output
        )
    except Exception as exc:
        raise CLIError(str(exc), ExitCode.ERROR) from exc
    if dry_run:
        typer.echo(" ".join(shlex.quote(part) for part in cmd))
        return
    try:
        code = run_install(
            runtime=runtime,
            skill=skill,
            agent=agent,
            force=force,
            project_dir=root,
            json_output=json_output,
        )
    except Exception as exc:
        raise CLIError(str(exc), ExitCode.ERROR) from exc
    if code != 0:
        raise typer.Exit(code)


def _run_show(name: str, *, legacy: bool) -> None:
    command = "skills show" if legacy else "skill show"
    try:
        content = skill_show_impl(name)
    except CLIError as exc:
        try:
            mode = resolve_mode()
        except ValueError:
            mode = "json"
        code = exc.exit_code
        if legacy and int(code) not in (int(ExitCode.OK), int(ExitCode.USAGE)):
            code = int(ExitCode.ERROR)
        fail(command, exc.message, code, mode=mode, legacy=legacy)
    typer.echo(content)


def _run_install(
    *,
    runtime: str,
    skill: str,
    agent: str | None,
    force: bool,
    cwd: Path | None,
    dry_run: bool,
    json_output: bool,
    legacy: bool,
) -> None:
    command = "skills install" if legacy else "skill install"
    try:
        skill_install_impl(
            runtime=runtime,
            skill=skill,
            agent=agent,
            force=force,
            cwd=cwd,
            dry_run=dry_run,
            json_output=json_output,
            legacy=legacy,
        )
    except CLIError as exc:
        mode = "json" if json_output else ("text" if sys_stdout_tty() else "json")
        code = exc.exit_code
        if legacy and int(code) not in (int(ExitCode.OK), int(ExitCode.USAGE)):
            code = int(ExitCode.ERROR)
        fail(command, exc.message, code, mode=mode, legacy=legacy)


def sys_stdout_tty() -> bool:
    import sys

    return sys.stdout.isatty()


@skill_app.command("list")
def skill_list(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List bundled agent skills with their descriptions."""
    run_command("skill list", skill_list_impl, fmt=fmt, as_json=as_json)


@skill_app.command("show")
def skill_show(
    name: Annotated[str, typer.Argument(help="Skill name, e.g. toikhoi-kit.")],
) -> None:
    """Print one bundled agent skill as raw Markdown."""
    _run_show(name, legacy=False)


@skill_app.command("install")
def skill_install(
    runtime: Annotated[
        str,
        typer.Option("--runtime", help="Skills CLI runner: auto (prefer bunx), bunx, or npx."),
    ] = "auto",
    skill: Annotated[
        str, typer.Option("--skill", help="Skill name or glob to install (default: all).")
    ] = "*",
    agent: Annotated[
        str | None,
        typer.Option("--agent", help="Target agent for skills CLI (default: detection)."),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Reinstall skills that already exist.")
    ] = False,
    cwd: Annotated[
        Path | None, typer.Option("--cwd", help="Project directory (default: current dir).")
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print the skills CLI command only.")
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Forward --json to the skills CLI.")
    ] = False,
) -> None:
    """Install bundled agent skills into the current project via bunx/npx skills."""
    _run_install(
        runtime=runtime,
        skill=skill,
        agent=agent,
        force=force,
        cwd=cwd,
        dry_run=dry_run,
        json_output=as_json,
        legacy=False,
    )
