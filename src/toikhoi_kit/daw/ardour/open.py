"""Open an Ardour session in the GUI via ``ardour9``."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .session import ArdourSession


class OpenError(RuntimeError):
    """Ardour GUI launcher could not start."""

    def __init__(self, message: str, *, command: list[str] | None = None) -> None:
        super().__init__(message)
        self.command = command or []


def open_command(
    session: ArdourSession | str | Path,
    *,
    executable: str | Path | None = None,
) -> list[str]:
    """Build the ``ardour9`` argument vector without running it."""
    sess = session if isinstance(session, ArdourSession) else ArdourSession(session)
    if executable is not None:
        exe = str(executable)
    else:
        found = shutil.which("ardour9")
        if not found:
            raise FileNotFoundError(
                "ardour9 was not found on PATH; install Ardour 9 or pass executable."
            )
        exe = found
    return [exe, str(sess.file)]


def open_session(
    session: ArdourSession | str | Path,
    *,
    executable: str | Path | None = None,
    dry_run: bool = False,
) -> Path | list[str]:
    """Launch Ardour GUI on the session's ``.ardour`` file.

    The process is detached so the CLI returns immediately. ``dry_run=True``
    returns the planned command list without executing it.
    """
    command = open_command(session, executable=executable)
    if dry_run:
        return command
    try:
        subprocess.Popen(
            command,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise OpenError(f"Could not execute ardour9: {exc}", command=command) from exc
    return Path(command[-1])


__all__ = ["OpenError", "open_command", "open_session"]
