"""Shared command runtime: error mapping, audio loading/writing and config I/O."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

from .errors import CLIError, ExitCode, require_path
from .output import CommandResult, _stdout_is_tty, emit_result, fail, resolve_mode

if TYPE_CHECKING:
    from ..core import AudioBuffer


def _legacy_code(code: int, legacy: bool) -> int:
    """Deprecated aliases keep the old failure code (1) while new commands use the table."""
    if not legacy or int(code) in (int(ExitCode.OK), int(ExitCode.USAGE)):
        return int(code)
    return int(ExitCode.ERROR)


def run_command(
    command: str,
    impl: Callable[[], CommandResult],
    *,
    fmt: str | None = None,
    as_json: bool = False,
    legacy: bool = False,
) -> None:
    """Run a command implementation, map errors to exit codes and emit output."""
    try:
        mode = resolve_mode(fmt, as_json)
    except ValueError as exc:
        fallback = "json" if as_json or not _stdout_is_tty() else "text"
        fail(command, str(exc), ExitCode.USAGE, mode=fallback, legacy=legacy)
    try:
        result = impl()
    except CLIError as exc:
        fail(
            command,
            exc.message,
            _legacy_code(exc.exit_code, legacy),
            mode=mode,
            legacy=legacy,
            details=exc.details,
            warnings=exc.warnings,
        )
    except Exception as exc:  # noqa: BLE001
        from ..providers import ProviderError

        if isinstance(exc, ProviderError):
            fail(
                command,
                str(exc),
                _legacy_code(ExitCode.PROVIDER, legacy),
                mode=mode,
                legacy=legacy,
                details={"job_id": exc.job_id} if exc.job_id else None,
            )
        elif isinstance(exc, (FileNotFoundError, KeyError)):
            message = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
            fail(
                command,
                message or type(exc).__name__,
                _legacy_code(ExitCode.NOT_FOUND, legacy),
                mode=mode,
                legacy=legacy,
            )
        elif isinstance(exc, (ImportError, ModuleNotFoundError)):
            fail(
                command,
                f"missing dependency: {exc}",
                _legacy_code(ExitCode.DEPENDENCY, legacy),
                mode=mode,
                legacy=legacy,
            )
        elif isinstance(exc, ValueError):
            fail(
                command,
                str(exc),
                _legacy_code(ExitCode.USAGE, legacy),
                mode=mode,
                legacy=legacy,
            )
        else:
            message = str(exc) or type(exc).__name__
            fail(
                command,
                message,
                _legacy_code(ExitCode.ERROR, legacy),
                mode=mode,
                legacy=legacy,
            )
    emit_result(command, result, mode=mode, legacy=legacy)
    code = _legacy_code(result.exit_code, legacy)
    if code:
        raise typer.Exit(code)


def load_buffer(path: Path) -> AudioBuffer:
    """Load an audio buffer, mapping not-found and decode errors to CLI errors."""
    from ..core import AudioBuffer

    require_path(path)
    try:
        return AudioBuffer.load(path)
    except Exception as exc:
        raise CLIError(f"cannot load {path}: {exc}", ExitCode.ERROR) from exc


def write_buffer(
    buffer: AudioBuffer,
    out: Path,
    src: Path | None = None,
    *,
    force: bool = False,
    subtype: str | None = None,
) -> Path:
    """Save a buffer to ``out``; refuse in-place overwrite unless ``force``."""
    if (
        src is not None
        and src.exists()
        and out.exists()
        and src.resolve() == out.resolve()
        and not force
    ):
        raise CLIError(
            f"refusing to overwrite input in place: {src} (pass --force or a different --output)",
            ExitCode.USAGE,
        )
    try:
        return buffer.save(out, subtype=subtype)
    except Exception as exc:
        raise CLIError(f"could not write {out}: {exc}", ExitCode.ERROR) from exc


def audio_result(
    buffer: AudioBuffer,
    out: Path,
    *,
    extra: dict[str, Any] | None = None,
    message: str | None = None,
) -> CommandResult:
    """Build the standard result for commands that write one audio file."""
    data: dict[str, Any] = {"out": str(out), **buffer.info()}
    if extra:
        data.update(extra)
    human = message or (
        f"Wrote {out} ({buffer.duration:.3f}s, {buffer.sample_rate} Hz, {buffer.channels}ch)"
    )
    return CommandResult(data=data, human=human, artifacts=[str(out)])


def load_yaml_json(path: Path, *, error_code: int = ExitCode.VALIDATION) -> Any:
    """Read a YAML or JSON file, mapping parse failures to ``error_code``."""
    import yaml

    require_path(path)
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CLIError(f"cannot parse {path}: {exc}", error_code) from exc


def write_json(path: Path, data: Any) -> Path:
    """Write JSON with parent directories, mapping I/O errors to CLI errors."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
        )
        return path
    except Exception as exc:
        raise CLIError(f"could not write {path}: {exc}", ExitCode.ERROR) from exc
