"""Non-interactive Ardour rendering via ``ardour9-export``."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from .session import ArdourSession

ALLOWED_BITS = (16, 24, 32)


class RenderError(RuntimeError):
    """Ardour export command failed or timed out."""

    def __init__(
        self,
        message: str,
        *,
        command: list[str] | None = None,
        returncode: int | None = None,
        stdout: str = "",
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.command = command or []
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _decode(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _session(session: ArdourSession | str | Path) -> ArdourSession:
    if isinstance(session, ArdourSession):
        return session
    return ArdourSession(session)


def render_command(
    session: ArdourSession | str | Path,
    out_path: str | Path,
    *,
    bits: int = 24,
    executable: str | Path | None = None,
) -> list[str]:
    """Build the ``ardour9-export`` argument vector without running it."""
    if bits not in ALLOWED_BITS:
        raise ValueError(f"bits must be one of {ALLOWED_BITS}, got {bits!r}")
    sess = _session(session)
    if executable is not None:
        exe = str(executable)
    else:
        found = shutil.which("ardour9-export")
        if not found:
            raise FileNotFoundError(
                "ardour9-export was not found on PATH; install Ardour 9 or pass executable."
            )
        exe = found
    return [
        exe,
        "-b",
        str(bits),
        "-o",
        str(Path(out_path)),
        str(sess.session_dir),
        sess.name,
    ]


def render_session(
    session: ArdourSession | str | Path,
    out_path: str | Path,
    bits: int = 24,
    executable: str | Path | None = None,
    timeout: float | None = None,
    dry_run: bool = False,
) -> Path | list[str]:
    """Render an Ardour session to ``out_path`` with ``ardour9-export``.

    ``dry_run=True`` returns the planned command list without executing it.
    Otherwise returns ``out_path`` after a successful (exit 0) render.
    """
    out = Path(out_path)
    command = render_command(
        session, out, bits=bits, executable=executable
    )
    if dry_run:
        return command
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RenderError(
            f"ardour9-export timed out after {timeout}s: {' '.join(command)}",
            command=command,
            returncode=None,
            stdout=_decode(exc.stdout),
            stderr=_decode(exc.stderr),
        ) from exc
    except OSError as exc:
        raise RenderError(
            f"Could not execute ardour9-export: {exc}",
            command=command,
            returncode=None,
        ) from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or "no output"
        raise RenderError(
            f"ardour9-export failed (exit {proc.returncode}): {detail}",
            command=command,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
    return out
