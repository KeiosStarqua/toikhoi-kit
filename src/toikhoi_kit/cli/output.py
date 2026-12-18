"""JSON envelope and human output rendering for the `tk` CLI."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Any, NoReturn

import typer

from .errors import ExitCode

SCHEMA_VERSION = "1.0"
_UNSET: Any = object()


@dataclass
class CommandResult:
    """Result of one CLI command in both machine and human forms."""

    data: Any
    human: str | list[str]
    warnings: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    status: str = "ok"
    exit_code: int = 0
    legacy_data: Any = _UNSET
    legacy_human: str | list[str] | None = None


def _stdout_is_tty() -> bool:
    # Compatibility: tests/legacy callers patch ``toikhoi_kit.cli._stdout_is_tty``.
    pkg = sys.modules.get("toikhoi_kit.cli")
    override = getattr(pkg, "_stdout_is_tty", None) if pkg is not None else None
    if override is not None and override is not _stdout_is_tty:
        return bool(override())
    return sys.stdout.isatty()


def resolve_mode(fmt: str | None = None, as_json: bool = False) -> str:
    """Resolve output mode: ``--format``/``--json`` override the TTY default."""
    if fmt not in (None, "text", "json"):
        raise ValueError("--format must be 'text' or 'json'")
    if as_json or fmt == "json":
        return "json"
    if fmt == "text":
        return "text"
    return "text" if _stdout_is_tty() else "json"


def _echo_lines(text: str | list[str]) -> None:
    for line in [text] if isinstance(text, str) else text:
        typer.echo(line)


def _envelope(command: str, result: CommandResult) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "status": result.status,
        "data": result.data,
        "warnings": list(result.warnings),
        "artifacts": list(result.artifacts),
    }


def emit_result(command: str, result: CommandResult, *, mode: str, legacy: bool = False) -> None:
    """Write a command result to stdout in JSON envelope or human text form."""
    if mode == "json":
        payload = (
            (result.data if result.legacy_data is _UNSET else result.legacy_data)
            if legacy
            else _envelope(command, result)
        )
        typer.echo(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return
    human = result.legacy_human if legacy and result.legacy_human is not None else result.human
    _echo_lines(human)


def fail(
    command: str,
    message: str,
    exit_code: int | ExitCode,
    *,
    mode: str,
    legacy: bool = False,
    details: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> NoReturn:
    """Report an execution error on stderr and exit with ``exit_code``."""
    if mode == "json":
        if legacy:
            body: dict[str, Any] = {"error": {"message": message}}
        else:
            error: dict[str, Any] = {
                "exit_code": int(exit_code),
                "message": message,
            }
            if details:
                error["details"] = details
            body = {
                "schema_version": SCHEMA_VERSION,
                "command": command,
                "status": "error",
                "data": None,
                "warnings": list(warnings or []),
                "artifacts": [],
                "error": error,
            }
        typer.echo(json.dumps(body, ensure_ascii=False, default=str), err=True)
    else:
        typer.echo(f"error: {message}", err=True)
    raise typer.Exit(int(exit_code))
