"""CLI exit codes and typed command errors."""

from __future__ import annotations

from enum import IntEnum
from pathlib import Path
from typing import Any


class ExitCode(IntEnum):
    """Process exit codes for the `tk` CLI."""

    OK = 0
    ERROR = 1
    USAGE = 2
    NOT_FOUND = 3
    VALIDATION = 4
    PROVIDER = 5
    DEPENDENCY = 6


class CLIError(Exception):
    """An expected CLI failure carrying an exit code and optional details."""

    def __init__(
        self,
        message: str,
        exit_code: int | ExitCode = ExitCode.ERROR,
        *,
        details: dict[str, Any] | None = None,
        warnings: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = int(exit_code)
        self.details = details
        self.warnings = list(warnings or [])


def require_path(path: str | Path, *, kind: str = "file", label: str | None = None) -> Path:
    """Validate that ``path`` exists as a file/dir/any path, or raise exit code 3."""
    target = Path(path)
    name = label or ("directory" if kind == "dir" else "path" if kind == "any" else "file")
    if not target.exists():
        raise CLIError(f"{name} not found: {target}", ExitCode.NOT_FOUND)
    if kind == "file" and not target.is_file():
        raise CLIError(f"{name} is not a file: {target}", ExitCode.NOT_FOUND)
    if kind == "dir" and not target.is_dir():
        raise CLIError(f"{name} is not a directory: {target}", ExitCode.NOT_FOUND)
    return target


def parse_csv(text: str | None) -> list[str]:
    """Split a comma/space-separated flag value into non-empty tokens."""
    if not text:
        return []
    return [part for part in (chunk.strip() for chunk in text.replace(",", " ").split()) if part]
