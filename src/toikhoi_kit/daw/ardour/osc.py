"""UDP OSC client (python-osc) and config helpers for a running Ardour session."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from pythonosc.udp_client import SimpleUDPClient

from .plugins import _atomic_write_text, ardour_config_path

DEFAULT_OSC_HOST = "127.0.0.1"
DEFAULT_OSC_PORT = 3819
OSC_PROTOCOL_NAME = "Open Sound Control (OSC)"
OscArg = int | float | str | bytes
_OSC_PROTOCOL_RE = re.compile(r'<Protocol\b[^>]*\bname="Open Sound Control \(OSC\)"[^>]*>')
_ACTIVE_ATTR_RE = re.compile(r'\bactive="[^"]*"')
_CONFIG_ATTR_RE = re.compile(r"\bconfig=")


@dataclass(frozen=True)
class OscConfigResult:
    """Outcome of reading or toggling Ardour's OSC control protocol in its config."""

    config: Path
    enabled: bool
    changed: bool
    running: bool
    dry_run: bool = False


def ardour_is_running() -> bool:
    """Return whether a GUI ``ardour9`` process appears to be running."""
    proc = Path("/proc")
    if not proc.is_dir():
        return False
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            continue
        if comm == "ardour9":
            return True
    return False


def _parse_config_xml(text: str, path: Path) -> ET.Element:
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"invalid Ardour config XML in {path}: {exc}") from exc


def _find_osc_protocol(root: ET.Element) -> ET.Element | None:
    protocols = root.find("ControlProtocols")
    if protocols is None:
        return None
    for protocol in protocols.findall("Protocol"):
        if protocol.get("name") == OSC_PROTOCOL_NAME:
            return protocol
    return None


def _osc_protocol_active(text: str, path: Path) -> bool:
    protocol = _find_osc_protocol(_parse_config_xml(text, path))
    if protocol is None:
        raise ValueError(f"OSC protocol entry not found in Ardour config: {path}")
    return protocol.get("active") == "1"


def osc_config_status(config_path: str | Path | None = None) -> OscConfigResult:
    """Read whether Ardour's OSC control protocol is enabled in the user config."""
    path = Path(config_path) if config_path is not None else ardour_config_path()
    if not path.is_file():
        raise FileNotFoundError(f"Ardour config not found: {path}")
    text = path.read_text(encoding="utf-8")
    return OscConfigResult(
        config=path,
        enabled=_osc_protocol_active(text, path),
        changed=False,
        running=ardour_is_running(),
    )


def set_osc_config(
    enabled: bool,
    config_path: str | Path | None = None,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> OscConfigResult:
    """Enable or disable Ardour's OSC protocol in the user config.

    Refuses to edit while ``ardour9`` is running unless ``force=True`` because
    Ardour rewrites its config on exit. The written entry includes ``config=""``;
    Ardour 9.11 ignores protocol entries without a ``config`` attribute.
    """
    path = Path(config_path) if config_path is not None else ardour_config_path()
    if not path.is_file():
        raise FileNotFoundError(f"Ardour config not found: {path}")
    running = ardour_is_running()
    if running and not force and not dry_run:
        raise RuntimeError(
            f"Ardour appears to be running; stop it before editing {path} "
            "(or pass --force; running Ardour overwrites this on exit)"
        )
    text = path.read_text(encoding="utf-8")
    root = _parse_config_xml(text, path)
    if root.find("ControlProtocols") is None:
        raise ValueError(f"Ardour config has no ControlProtocols section: {path}")
    protocol = _find_osc_protocol(root)
    value = "1" if enabled else "0"
    if protocol is not None:
        match = _OSC_PROTOCOL_RE.search(text)
        if match is None:
            raise ValueError(f"OSC protocol entry not found in Ardour config: {path}")
        tag = match.group(0)
        new_tag = _ACTIVE_ATTR_RE.sub(f'active="{value}"', tag, count=1)
        if new_tag == tag and not _ACTIVE_ATTR_RE.search(tag):
            end = "/>" if tag.endswith("/>") else ">"
            new_tag = f'{tag[: -len(end)].rstrip()} active="{value}"{end}'
        if not _CONFIG_ATTR_RE.search(new_tag):
            end = "/>" if new_tag.endswith("/>") else ">"
            new_tag = f'{new_tag[: -len(end)].rstrip()} config=""{end}'
        new_text = text[: match.start()] + new_tag + text[match.end() :]
        changed = protocol.get("active") != value
    else:
        closing = re.search(r"^([ \t]*)</ControlProtocols>", text, re.MULTILINE)
        if closing is None:
            raise ValueError(f"Ardour config has no ControlProtocols section: {path}")
        line = (
            f'{closing.group(1)}  <Protocol name="Open Sound Control (OSC)" '
            f'active="{value}" config=""/>\n'
        )
        new_text = text[: closing.start()] + line + text[closing.start() :]
        changed = True
    if changed and not dry_run:
        _atomic_write_text(path, new_text)
    return OscConfigResult(
        config=path,
        enabled=enabled,
        changed=changed,
        running=running,
        dry_run=dry_run,
    )


def _strip_id(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"OSC strip id must be a positive int: {value!r}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite: {value!r}")
    return value


class ArdourOSCClient:
    """Send transport and strip commands to a running Ardour via UDP OSC.

    Ardour must have the Open Sound Control surface enabled (Edit > Preferences >
    Control Surfaces > OSC, default port 3819). Strip ids are OSC strip identifiers,
    not session route UUIDs.
    """

    def __init__(
        self,
        host: str = DEFAULT_OSC_HOST,
        port: int = DEFAULT_OSC_PORT,
        *,
        client: Any | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._client = client if client is not None else SimpleUDPClient(host, port)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def send(self, address: str, *args: OscArg) -> None:
        """Send one OSC message to the configured host and port."""
        for arg in args:
            if isinstance(arg, bool):
                raise TypeError("bool OSC arguments are not supported; pass 1/0")
        self._client.send_message(address, list(args))

    def play(self) -> None:
        self.send("/transport_play")

    def stop(self) -> None:
        self.send("/transport_stop")

    def save(self) -> None:
        self.send("/save_state")

    def goto_start(self) -> None:
        self.send("/goto_start")

    def set_gain(self, strip_id: int, gain_db: float) -> None:
        self.send("/strip/gain", _strip_id(strip_id), _finite("gain_db", gain_db))

    def set_mute(self, strip_id: int, enabled: bool) -> None:
        self.send("/strip/mute", _strip_id(strip_id), int(bool(enabled)))

    def set_solo(self, strip_id: int, enabled: bool) -> None:
        self.send("/strip/solo", _strip_id(strip_id), int(bool(enabled)))

    def set_pan(self, strip_id: int, position: float) -> None:
        self.send(
            "/strip/pan_stereo_position",
            _strip_id(strip_id),
            _finite("position", position),
        )

    def action(self, name: str) -> None:
        if not name:
            raise ValueError("action name must not be empty")
        self.send("/access_action", name)
