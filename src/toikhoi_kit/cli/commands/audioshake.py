"""`tk audioshake` commands: run AudioShake models, list models/tasks and auth."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode
from ..options import DryRunOption, JsonFlag, OutputFormat
from ..output import CommandResult

audioshake_app = typer.Typer(
    no_args_is_help=True,
    help="AudioShake: stems, transcription, dialog and other models on files, folders or URLs.",
)
tasks_app = typer.Typer(no_args_is_help=True, help="Inspect AudioShake tasks.")
auth_app = typer.Typer(
    no_args_is_help=True,
    help="AudioShake authentication: login, set API key, whoami and logout.",
)
audioshake_app.add_typer(tasks_app, name="tasks")
audioshake_app.add_typer(auth_app, name="auth")


def _translate(fn: Any) -> Any:
    from ...audioshake import AudioShakeServiceError

    try:
        return fn()
    except CLIError:
        raise
    except AudioShakeServiceError as exc:
        codes = {
            "usage": ExitCode.USAGE,
            "auth": ExitCode.PROVIDER,
            "network": ExitCode.PROVIDER,
            "provider": ExitCode.PROVIDER,
            "dependency": ExitCode.DEPENDENCY,
        }
        raise CLIError(exc.message, codes.get(exc.kind, ExitCode.ERROR)) from exc
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc


def audioshake_run_impl(
    sources: list[str],
    models: list[str],
    *,
    output: Path | None = None,
    output_format: str | None = None,
    residual: bool = False,
    language: str | None = None,
    num_speakers: int | None = None,
    recursive: bool = False,
    download: bool = True,
    timeout: float = 3600.0,
    poll_interval: float = 10.0,
    dry_run: bool = False,
) -> CommandResult:
    from ...audioshake import run_sources

    data = _translate(
        lambda: run_sources(
            sources,
            models,
            output_dir=output,
            format=output_format,
            residual=residual,
            language=language,
            num_speakers=num_speakers,
            download=download,
            timeout=timeout,
            poll_interval=poll_interval,
            recursive=recursive,
            dry_run=dry_run,
        )
    )
    if data["dry_run"]:
        human = [
            (
                f"dry-run: would run {', '.join(data['models'])} on "
                f"{len(data['sources'])} source(s) -> {data['output_dir']}/"
            )
        ]
        human.extend(f"  {entry['source']} -> {entry['output_dir']}" for entry in data["sources"])
        return CommandResult(data=data, human=human)

    human = [
        (
            f"models: {', '.join(data['models'])}  sources: {len(data['sources'])}  "
            f"output: {data['output_dir']}/"
        )
    ]
    artifacts: list[str] = []
    failed_entries: list[dict[str, Any]] = []
    for entry in data["sources"]:
        status = entry["status"]
        if status == "completed":
            mark = "ok"
        elif status == "partial":
            mark = "partial"
        else:
            mark = "failed"
            failed_entries.append(entry)
        cost = "" if entry["cost"] is None else f"  cost={entry['cost']:g}"
        error = f"  error={entry['error']}" if entry["error"] else ""
        human.append(
            f"  [{mark}] {entry['source']}  task={entry['task_id']}  "
            f"files={len(entry['files'])}{cost}{error}"
        )
        artifacts.extend(entry["files"])
    summary = data["summary"]
    human.append(
        f"completed: {summary['completed']}  partial: {summary['partial']}  "
        f"failed: {summary['failed']}  files: {summary['files_written']}  "
        f"total_cost: {summary['total_cost']:g}"
    )

    if summary["failed"] or summary["partial"]:
        kinds = {
            entry.get("error_kind") for entry in data["sources"] if entry["status"] != "completed"
        }
        if kinds & {"auth", "network", "provider"}:
            code = ExitCode.PROVIDER
        elif "dependency" in kinds:
            code = ExitCode.DEPENDENCY
        else:
            code = ExitCode.ERROR
        warnings = [
            f"{entry['source']}: {entry['error'] or entry['status']}"
            for entry in data["sources"]
            if entry["status"] != "completed"
        ]
        return CommandResult(
            data=data,
            human=human,
            warnings=warnings,
            artifacts=artifacts,
            status="failed",
            exit_code=int(code),
        )
    return CommandResult(data=data, human=human, artifacts=artifacts)


def audioshake_models_impl(*, all_models: bool = False) -> CommandResult:
    from ...audioshake import list_models

    data = _translate(lambda: list_models(all_models=all_models))
    human = []
    for model in data:
        cost = (
            f"{model['credits_per_minute']:g} credits/min"
            if model["credits_per_minute"] is not None
            else "cost n/a"
        )
        formats = ",".join(model["output_formats"]) or "-"
        access = "" if model["enabled"] else f"  access={model['access']}"
        human.append(f"{model['id']}  {model['category']}  {cost}  formats={formats}{access}")
    if not human:
        human = ["No AudioShake models available for this account."]
    return CommandResult(data=data, human=human)


def audioshake_tasks_list_impl(*, limit: int = 20, since: str | None = None) -> CommandResult:
    from ...audioshake import list_tasks

    data = _translate(lambda: list_tasks(limit=limit, since=since))
    human = []
    for task in data:
        models = ", ".join(target["model"] for target in task["targets"]) or "-"
        created = task["created_at"] or "-"
        human.append(
            f"{task['id']}  {created}  {models}  status={task['status']}  cost={task['cost']:g}"
        )
    if not human:
        human = ["No AudioShake tasks found."]
    return CommandResult(data=data, human=human)


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@audioshake_app.command("run")
def audioshake_run(
    sources: Annotated[list[str], typer.Argument(help="Input files, folders or URLs.")],
    models: Annotated[
        list[str],
        typer.Option(
            "-m",
            "--models",
            "--model",
            help="Models to run; repeat or comma-separate (e.g. vocals,drums).",
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="Output directory; one sub-directory per source (default: audioshake-output).",
        ),
    ] = None,
    output_format: Annotated[
        str | None,
        typer.Option(
            "--output-format",
            "-f",
            help="Output formats (comma list), e.g. mp3 or srt,json.",
        ),
    ] = None,
    residual: Annotated[
        bool, typer.Option("--residual", help="Also return what each model did not capture.")
    ] = False,
    language: Annotated[
        str | None,
        typer.Option("--language", help="Language for transcription/alignment (en, vi...)."),
    ] = None,
    num_speakers: Annotated[
        int | None,
        typer.Option("--num-speakers", min=1, help="Speaker count for multi_voice."),
    ] = None,
    recursive: Annotated[
        bool, typer.Option("--recursive", "-r", help="Descend into sub-directories.")
    ] = False,
    no_download: Annotated[
        bool, typer.Option("--no-download", help="Leave results in AudioShake storage.")
    ] = False,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait per source.")
    ] = 3600.0,
    poll_interval: Annotated[
        float, typer.Option("--poll-interval", help="Seconds between status checks.")
    ] = 10.0,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Run AudioShake models on files, folders or URLs; writes one folder per source."""
    run_command(
        "audioshake run",
        lambda: audioshake_run_impl(
            list(sources),
            list(models),
            output=output,
            output_format=output_format,
            residual=residual,
            language=language,
            num_speakers=num_speakers,
            recursive=recursive,
            download=not no_download,
            timeout=timeout,
            poll_interval=poll_interval,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@audioshake_app.command("models")
def audioshake_models(
    all_models: Annotated[
        bool, typer.Option("--all", help="Include models that need access requests.")
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List AudioShake models available to this account with cost and formats."""
    run_command(
        "audioshake models",
        lambda: audioshake_models_impl(all_models=all_models),
        fmt=fmt,
        as_json=as_json,
    )


@tasks_app.command("list")
def audioshake_tasks_list(
    limit: Annotated[
        int, typer.Option("--limit", min=1, help="Show at most N tasks, newest first.")
    ] = 20,
    since: Annotated[
        str | None,
        typer.Option("--since", help="Only tasks after an ISO date/time or 24h, 7d, 30m."),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List recent AudioShake tasks, newest first."""
    run_command(
        "audioshake tasks list",
        lambda: audioshake_tasks_list_impl(limit=limit, since=since),
        fmt=fmt,
        as_json=as_json,
    )


# ---------------------------------------------------------------------------
# Auth commands reuse the existing AudioShake auth implementation.
# ---------------------------------------------------------------------------
@auth_app.command("set-key")
def audioshake_auth_set_key(
    api_key: Annotated[
        str | None,
        typer.Argument(help="API key. Omit to read from stdin or a hidden prompt."),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Store an AudioShake API key in the owner-only credentials file."""
    from .vocal_lyrics import vocal_lyrics_auth_set_key_impl

    run_command(
        "audioshake auth set-key",
        lambda: vocal_lyrics_auth_set_key_impl(api_key),
        fmt=fmt,
        as_json=as_json,
    )


@auth_app.command("login")
def audioshake_auth_login(
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Print the sign-in URL instead of opening it.")
    ] = False,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for browser sign-in.")
    ] = 300.0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Sign in through AudioShake's browser flow and cache the session."""
    from .vocal_lyrics import vocal_lyrics_auth_login_impl

    run_command(
        "audioshake auth login",
        lambda: vocal_lyrics_auth_login_impl(open_browser=not no_browser, timeout=timeout),
        fmt=fmt,
        as_json=as_json,
    )


@auth_app.command("whoami")
def audioshake_auth_whoami(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show which AudioShake credential would be used (never prints secrets)."""
    from .vocal_lyrics import vocal_lyrics_auth_whoami_impl

    run_command(
        "audioshake auth whoami",
        vocal_lyrics_auth_whoami_impl,
        fmt=fmt,
        as_json=as_json,
    )


@auth_app.command("logout")
def audioshake_auth_logout(
    everything: Annotated[
        bool, typer.Option("--all", help="Forget cached sessions for every API host.")
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Sign out, forget the cached session and remove a stored API key."""
    from .vocal_lyrics import vocal_lyrics_auth_logout_impl

    run_command(
        "audioshake auth logout",
        lambda: vocal_lyrics_auth_logout_impl(everything=everything),
        fmt=fmt,
        as_json=as_json,
    )
