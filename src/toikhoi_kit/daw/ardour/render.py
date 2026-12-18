"""Non-interactive Ardour rendering via ``ardour9-export``."""

from __future__ import annotations

import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from datetime import datetime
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


def timestamp_suffix(moment: datetime | None = None) -> str:
    """Return the output filename timestamp postfix, e.g. ``20261218-093000``."""
    return (moment or datetime.now()).strftime("%Y%m%d-%H%M%S")


def timestamped_path(path: str | Path, stamp: str | None = None) -> Path:
    """Append ``_<YYYYMMDD-HHMMSS>`` before the file suffix."""
    p = Path(path)
    return p.with_name(f"{p.stem}_{stamp or timestamp_suffix()}{p.suffix}")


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


def _validate_mute_routes(session: ArdourSession, mute_routes: Sequence[str]) -> None:
    known = {r.get("name") for r in session.root.findall("Routes/Route")}
    missing = sorted(set(mute_routes) - known)
    if missing:
        raise ValueError(f"unknown route(s) to mute: {', '.join(missing)}")


def _mute_xml(session_file: Path, mute_routes: Sequence[str]) -> None:
    tree = ET.parse(session_file)
    root = tree.getroot()
    wanted = set(mute_routes)
    for route in root.findall("Routes/Route"):
        if route.get("name") not in wanted:
            continue
        mute_master = route.find("MuteMaster")
        if mute_master is not None:
            mute_master.set("muted", "1")
        for control in route.findall("Controllable"):
            if control.get("name") == "mute":
                control.set("value", "1")
        for control in route.findall("Processor/Controllable"):
            if control.get("name") == "mute":
                control.set("value", "1")
    ET.indent(tree, space="  ")
    xml = ET.tostring(root, encoding="unicode").replace(" />", "/>")
    session_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n' + xml + "\n", encoding="utf-8"
    )


def _execute(command: list[str], out_path: str | Path, timeout: float | None) -> Path:
    out = Path(out_path)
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


def render_session(
    session: ArdourSession | str | Path,
    out_path: str | Path,
    bits: int = 24,
    executable: str | Path | None = None,
    timeout: float | None = None,
    dry_run: bool = False,
    mute_routes: Sequence[str] = (),
) -> Path | list[str]:
    """Render an Ardour session to ``out_path`` with ``ardour9-export``.

    ``mute_routes`` temporarily mutes named track/bus routes in the session XML
    during the render (e.g. ``("Vocal Bus",)`` for an instrumental beat) and
    restores the session file and ``instant.xml`` afterwards. ``dry_run=True``
    returns the planned command list without executing it.
    """
    sess = _session(session)
    _validate_mute_routes(sess, mute_routes)
    command = render_command(session, out_path, bits=bits, executable=executable)
    if dry_run:
        return command
    if not mute_routes:
        return _execute(command, out_path, timeout)
    xml_backup = sess.file.read_bytes()
    instant = sess.session_dir / "instant.xml"
    instant_backup = instant.read_bytes() if instant.exists() else None
    try:
        _mute_xml(sess.file, mute_routes)
        return _execute(command, out_path, timeout)
    finally:
        sess.file.write_bytes(xml_backup)
        if instant_backup is not None:
            instant.write_bytes(instant_backup)
