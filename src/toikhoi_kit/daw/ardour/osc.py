"""UDP OSC client (python-osc) and config helpers for a running Ardour session."""

from __future__ import annotations

import math
import re
import socket
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from pythonosc.osc_message import OscMessage
from pythonosc.udp_client import SimpleUDPClient

from .plugins import _atomic_write_text, ardour_config_path

DEFAULT_OSC_HOST = "127.0.0.1"
DEFAULT_OSC_PORT = 3819
DEFAULT_OSC_REPLY_PORT = 8000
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


@dataclass(frozen=True)
class OscReply:
    """One decoded OSC message received from Ardour."""

    address: str
    args: tuple[Any, ...]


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


# Ardour 9.11 OSC buttons that accept no args (or an optional float key press).
_SIMPLE_ACTIONS: dict[str, str] = {
    "refresh": "/refresh",
    "group_list": "/group/list",
    "surface_list": "/surface/list",
    "add_marker": "/add_marker",
    "loop_toggle": "/loop_toggle",
    "goto_start": "/goto_start",
    "goto_end": "/goto_end",
    "rewind": "/rewind",
    "ffwd": "/ffwd",
    "transport_stop": "/transport_stop",
    "transport_play": "/transport_play",
    "save_state": "/save_state",
    "prev_marker": "/prev_marker",
    "next_marker": "/next_marker",
    "undo": "/undo",
    "redo": "/redo",
    "toggle_punch_in": "/toggle_punch_in",
    "toggle_punch_out": "/toggle_punch_out",
    "rec_enable_toggle": "/rec_enable_toggle",
    "toggle_all_rec_enables": "/toggle_all_rec_enables",
    "arm_tracks_toggle_punch": "/arm_tracks_toggle_punch",
    "toggle_punch": "/toggle_punch",
    "all_tracks_rec_in": "/all_tracks_rec_in",
    "all_tracks_rec_out": "/all_tracks_rec_out",
    "cancel_all_solos": "/cancel_all_solos",
    "remove_marker": "/remove_marker",
    "mark_in": "/mark_in",
    "mark_out": "/mark_out",
    "toggle_click": "/toggle_click",
    "midi_panic": "/midi_panic",
    "stop_forget": "/stop_forget",
    "set_punch_range": "/set_punch_range",
    "set_loop_range": "/set_loop_range",
    "set_session_range": "/set_session_range",
    "toggle_monitor_mute": "/toggle_monitor_mute",
    "toggle_monitor_dim": "/toggle_monitor_dim",
    "toggle_monitor_mono": "/toggle_monitor_mono",
    "quick_snapshot_switch": "/quick_snapshot_switch",
    "quick_snapshot_stay": "/quick_snapshot_stay",
    "fit_1_track": "/fit_1_track",
    "fit_2_tracks": "/fit_2_tracks",
    "fit_4_tracks": "/fit_4_tracks",
    "fit_8_tracks": "/fit_8_tracks",
    "fit_16_tracks": "/fit_16_tracks",
    "fit_32_tracks": "/fit_32_tracks",
    "fit_all_tracks": "/fit_all_tracks",
    "zoom_100_ms": "/zoom_100_ms",
    "zoom_1_sec": "/zoom_1_sec",
    "zoom_10_sec": "/zoom_10_sec",
    "zoom_1_min": "/zoom_1_min",
    "zoom_5_min": "/zoom_5_min",
    "zoom_10_min": "/zoom_10_min",
    "zoom_to_session": "/zoom_to_session",
    "temporal_zoom_in": "/temporal_zoom_in",
    "temporal_zoom_out": "/temporal_zoom_out",
    "scroll_up_1_track": "/scroll_up_1_track",
    "scroll_dn_1_track": "/scroll_dn_1_track",
    "scroll_up_1_page": "/scroll_up_1_page",
    "scroll_dn_1_page": "/scroll_dn_1_page",
    "bank_up": "/bank_up",
    "bank_down": "/bank_down",
    "select_previous": "/select/previous",
    "select_next": "/select/next",
    "strip_custom_clear": "/strip/custom/clear",
    "toggle_roll": "/toggle_roll",
}


def list_simple_actions() -> list[str]:
    """Return the names accepted by :meth:`ArdourOSCClient.trigger`."""
    return sorted(_SIMPLE_ACTIONS)


def _strip_id(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"OSC strip id must be a positive int: {value!r}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite: {value!r}")
    return value


def _parse_reply(data: bytes) -> OscReply:
    msg = OscMessage(data)
    return OscReply(msg.address, tuple(msg.params))


class ArdourOSCClient:
    """Send OSC commands to a running Ardour via UDP and collect replies.

    Ardour must have the Open Sound Control surface enabled (Edit > Preferences >
    Control Surfaces > OSC, default port 3819). Strip ids are OSC strip identifiers,
    not session route UUIDs. Ardour sends query replies to UDP port 8000 by default.
    """

    def __init__(
        self,
        host: str = DEFAULT_OSC_HOST,
        port: int = DEFAULT_OSC_PORT,
        *,
        client: Any | None = None,
        reply_port: int = DEFAULT_OSC_REPLY_PORT,
    ) -> None:
        self.host = host
        self.port = port
        self.reply_port = reply_port
        self._client = client if client is not None else SimpleUDPClient(host, port)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def send(self, address: str, *args: OscArg) -> None:
        """Send one OSC message to the configured host and port."""
        if not address.startswith("/"):
            raise ValueError(f"OSC address must start with '/': {address!r}")
        for arg in args:
            if isinstance(arg, bool):
                raise TypeError("bool OSC arguments are not supported; pass 1/0")
        self._client.send_message(address, list(args))

    def _reply_socket(self, sock: Any | None, reply_port: int | None) -> tuple[Any, bool]:
        if sock is not None:
            return sock, False
        port = self.reply_port if reply_port is None else reply_port
        created = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            created.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            created.bind(("", port))
        except OSError as exc:
            created.close()
            raise RuntimeError(f"could not bind OSC reply port {port}: {exc}") from exc
        return created, True

    def request(
        self,
        address: str,
        *args: OscArg,
        timeout: float = 1.0,
        count: int | None = None,
        reply_port: int | None = None,
        sock: Any | None = None,
    ) -> list[OscReply]:
        """Send a query and collect Ardour replies received on the reply port."""
        recv_socket, owned = self._reply_socket(sock, reply_port)
        try:
            recv_socket.settimeout(timeout)
            self.send(address, *args)
            replies: list[OscReply] = []
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                recv_socket.settimeout(remaining)
                try:
                    data, _ = recv_socket.recvfrom(65535)
                except TimeoutError:
                    break
                replies.append(_parse_reply(data))
                if count is not None and len(replies) >= count:
                    break
            return replies
        finally:
            if owned:
                recv_socket.close()

    def receive(
        self,
        *,
        timeout: float = 1.0,
        count: int | None = None,
        reply_port: int | None = None,
        sock: Any | None = None,
    ) -> list[OscReply]:
        """Collect pending feedback messages on the reply port without sending."""
        recv_socket, owned = self._reply_socket(sock, reply_port)
        try:
            replies: list[OscReply] = []
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                recv_socket.settimeout(remaining)
                try:
                    data, _ = recv_socket.recvfrom(65535)
                except TimeoutError:
                    break
                replies.append(_parse_reply(data))
                if count is not None and len(replies) >= count:
                    break
            return replies
        finally:
            if owned:
                recv_socket.close()

    # --- global / transport / editing ---
    def trigger(self, name: str, value: float | bool | None = None) -> None:
        """Send a named Ardour OSC button/action from ``SIMPLE_ACTIONS``."""
        if name not in _SIMPLE_ACTIONS:
            raise ValueError(f"unknown OSC trigger: {name!r}")
        if value is None:
            self.send(_SIMPLE_ACTIONS[name])
        else:
            self.send(
                _SIMPLE_ACTIONS[name],
                _finite(name, float(int(value) if isinstance(value, bool) else value)),
            )

    def play(self) -> None:
        self.send("/transport_play")

    def stop(self) -> None:
        self.send("/transport_stop")

    def save(self) -> None:
        self.send("/save_state")

    def goto_start(self) -> None:
        self.send("/goto_start")

    def goto_end(self) -> None:
        self.send("/goto_end")

    def undo(self) -> None:
        self.send("/undo")

    def redo(self) -> None:
        self.send("/redo")

    def set_transport_speed(self, speed: float) -> None:
        self.send("/set_transport_speed", _finite("speed", speed))

    def locate(self, frame: int, roll: bool = False) -> None:
        if not isinstance(frame, int) or isinstance(frame, bool) or frame < 0:
            raise ValueError(f"locate frame must be a non-negative int: {frame!r}")
        self.send("/locate", frame, int(bool(roll)))

    def loop_location(self, start: int, end: int) -> None:
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < 0:
            raise ValueError("loop location bounds must be non-negative ints")
        self.send("/loop_location", start, end)

    def scrub(self, position: float) -> None:
        self.send("/scrub", _finite("position", position))

    def jog(self, position: float) -> None:
        self.send("/jog", _finite("position", position))

    def set_jog_mode(self, value: float) -> None:
        self.send("/jog/mode", _finite("value", value))

    def jump_bars(self, bars: float) -> None:
        self.send("/jump_bars", _finite("bars", bars))

    def jump_seconds(self, seconds: float) -> None:
        self.send("/jump_seconds", _finite("seconds", seconds))

    def add_marker(self, name: str | None = None) -> None:
        if name is None:
            self.send("/add_marker")
        else:
            if not name:
                raise ValueError("marker name must not be empty")
            self.send("/add_marker", name)

    def add_section(self, name: str) -> None:
        if not name:
            raise ValueError("section name must not be empty")
        self.send("/add_section", name)

    def rename_marker(self, name: str, new_name: str | None = None) -> None:
        if not name:
            raise ValueError("marker name must not be empty")
        if new_name is None:
            self.send("/rename_marker", name)
        else:
            if not new_name:
                raise ValueError("new marker name must not be empty")
            self.send("/rename_marker", name, new_name)

    def rename_marker_at_playhead(self, name: str) -> None:
        if not name:
            raise ValueError("marker name must not be empty")
        self.send("/rename_marker", name)

    def goto_marker(self, name: str) -> None:
        if not name:
            raise ValueError("marker name must not be empty")
        self.send("/goto_marker", name)

    def locate_to_marker(self, name: str) -> None:
        if not name:
            raise ValueError("marker name must not be empty")
        self.send("/locate_to_marker", name)

    def set_session_name(self, name: str) -> None:
        if not name:
            raise ValueError("session name must not be empty")
        self.send("/session_name", name)

    def set_click_level(self, level: float) -> None:
        self.send("/click/level", _finite("level", level))

    def trigger_cue_row(self, row: int) -> None:
        self.send("/trigger_cue_row", row)

    def trigger_stop_all(self, row: int) -> None:
        self.send("/trigger_stop_all", row)

    def trigger_stop(self, row: int, col: int) -> None:
        self.send("/trigger_stop", row, col)

    def trigger_bang(self, row: int, col: int) -> None:
        self.send("/trigger_bang", row, col)

    def trigger_unbang(self, row: int, col: int) -> None:
        self.send("/trigger_unbang", row, col)

    def tbank_step_route(self, step: int) -> None:
        self.send("/tbank_step_route", step)

    def tbank_step_row(self, step: int) -> None:
        self.send("/tbank_step_row", step)

    def store_mixer_scene(self, index: int) -> None:
        self.send("/store_mixer_scene", index)

    def recall_mixer_scene(self, index: int) -> None:
        self.send("/recall_mixer_scene", index)

    def action(self, name: str) -> None:
        """Trigger an Ardour menu action via ``/access_action`` (e.g. ``Common/Save``)."""
        if not name:
            raise ValueError("action name must not be empty")
        self.send("/access_action", name)

    def use_group(self, enabled: bool) -> None:
        self.send("/use_group", int(bool(enabled)))

    # --- strip controls ---
    def strip(self, strip_id: int, control: str, *args: OscArg) -> None:
        """Send ``/strip/<control> <strip_id> [args...]``."""
        if not control:
            raise ValueError("strip control must not be empty")
        self.send(f"/strip/{control}", _strip_id(strip_id), *args)

    def set_gain(self, strip_id: int, gain_db: float) -> None:
        self.strip(strip_id, "gain", _finite("gain_db", gain_db))

    def set_mute(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "mute", int(bool(enabled)))

    def set_solo(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "solo", int(bool(enabled)))

    def set_pan(self, strip_id: int, position: float) -> None:
        self.strip(strip_id, "pan_stereo_position", _finite("position", position))

    def set_fader(self, strip_id: int, position: float) -> None:
        self.strip(strip_id, "fader", _finite("position", position))

    def set_db_delta(self, strip_id: int, delta_db: float) -> None:
        self.strip(strip_id, "db_delta", _finite("delta_db", delta_db))

    def set_trim_db(self, strip_id: int, trim_db: float) -> None:
        self.strip(strip_id, "trimdB", _finite("trim_db", trim_db))

    def set_pan_width(self, strip_id: int, width: float) -> None:
        self.strip(strip_id, "pan_stereo_width", _finite("width", width))

    def set_solo_isolate(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "solo_iso", int(bool(enabled)))

    def set_solo_safe(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "solo_safe", int(bool(enabled)))

    def set_monitor_input(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "monitor_input", int(bool(enabled)))

    def set_monitor_disk(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "monitor_disk", int(bool(enabled)))

    def set_rec_enable(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "recenable", int(bool(enabled)))

    def set_record_safe(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "record_safe", int(bool(enabled)))

    def set_hidden(self, strip_id: int, hidden: bool) -> None:
        self.strip(strip_id, "hide", int(bool(hidden)))

    def select_strip(self, strip_id: int) -> None:
        # Ardour ignores non-zero press events and selects on 0 (button release).
        self.strip(strip_id, "select", 0)

    def set_polarity(self, strip_id: int, inverted: bool) -> None:
        self.strip(strip_id, "polarity", int(bool(inverted)))

    def set_strip_name(self, strip_id: int, name: str) -> None:
        if not name:
            raise ValueError("strip name must not be empty")
        self.strip(strip_id, "name", name)

    def set_strip_group(self, strip_id: int, group: str) -> None:
        self.strip(strip_id, "group", group)

    def set_strip_comment(self, strip_id: int, comment: str) -> None:
        self.strip(strip_id, "comment", comment)

    def assign_vca(self, strip_id: int, vca_name: str, enabled: bool = True) -> None:
        self.strip(strip_id, "vca", vca_name, int(bool(enabled)))

    def toggle_vca(self, strip_id: int, vca_name: str) -> None:
        self.strip(strip_id, "vca/toggle", vca_name)

    def expand_strip(self, strip_id: int, enabled: bool) -> None:
        self.strip(strip_id, "expand", int(bool(enabled)))

    def _strip_query(self, strip_id: int, control: str) -> None:
        self.send(f"/strip/{control}", _strip_id(strip_id))

    def query_strip_gain(self, strip_id: int) -> None:
        self._strip_query(strip_id, "gain")

    def query_strip_fader(self, strip_id: int) -> None:
        self._strip_query(strip_id, "fader")

    def query_strip_mute(self, strip_id: int) -> None:
        self._strip_query(strip_id, "mute")

    def query_strip_solo(self, strip_id: int) -> None:
        self._strip_query(strip_id, "solo")

    def strip_list(self) -> None:
        self.send("/strip")

    def strip_list_legacy(self) -> None:
        self.send("/strip/list")

    def strip_listen(self, *strip_ids: int) -> None:
        self.send("/strip/listen", *[_strip_id(i) for i in strip_ids])

    def strip_ignore(self, *strip_ids: int) -> None:
        self.send("/strip/ignore", *[_strip_id(i) for i in strip_ids])

    def set_custom_mode(self, state: float) -> None:
        self.send("/strip/custom/mode", _finite("state", state))

    def set_custom_clear(self) -> None:
        self.send("/strip/custom/clear")

    def query_strip_state(
        self,
        strip_id: int,
        *,
        timeout: float = 1.0,
        reply_port: int | None = None,
        sock: Any | None = None,
    ) -> dict[str, Any] | None:
        """Query ``/strip/state`` and decode the ``#reply`` payload when present."""
        # Ardour's /strip/state query indexes session routes from 0, while OSC strip ids start at 1.
        replies = self.request(
            "/strip/state/#current_value",
            _strip_id(strip_id) - 1,
            timeout=timeout,
            reply_port=reply_port,
            sock=sock,
        )
        for reply in replies:
            if reply.address in ("/reply", "#reply") and reply.args:
                if reply.args[0] != "/strip/state":
                    continue
                args = reply.args[1:]
                if len(args) >= 2 and args[1] == "not found":
                    return None
                if len(args) >= 6:
                    return {
                        "kind": args[0],
                        "name": args[1],
                        "inputs": args[2],
                        "outputs": args[3],
                        "muted": bool(args[4]),
                        "soloed": bool(args[5]),
                    }
        return None

    # --- plugins, sends, receives ---
    def plugin_list(self, strip_id: int) -> None:
        self.send("/strip/plugin/list", _strip_id(strip_id))

    def plugin_descriptor(self, strip_id: int, plugin_id: int) -> None:
        self.send("/strip/plugin/descriptor", _strip_id(strip_id), plugin_id)

    def plugin_parameter(self, strip_id: int, plugin_id: int, param_id: int, value: float) -> None:
        self.send(
            "/strip/plugin/parameter",
            _strip_id(strip_id),
            plugin_id,
            param_id,
            _finite("value", value),
        )

    def plugin_parameter_print(self, strip_id: int, plugin_id: int, param_id: int) -> None:
        self.send("/strip/plugin/parameter/print", _strip_id(strip_id), plugin_id, param_id)

    def plugin_activate(self, strip_id: int, plugin_id: int) -> None:
        self.send("/strip/plugin/activate", _strip_id(strip_id), plugin_id)

    def plugin_deactivate(self, strip_id: int, plugin_id: int) -> None:
        self.send("/strip/plugin/deactivate", _strip_id(strip_id), plugin_id)

    def plugin_reset(self, strip_id: int, plugin_id: int) -> None:
        self.send("/strip/plugin/reset", _strip_id(strip_id), plugin_id)

    def set_send_gain(self, strip_id: int, send_id: int, gain_db: float) -> None:
        self.send("/strip/send/gain", _strip_id(strip_id), send_id, _finite("gain_db", gain_db))

    def set_send_fader(self, strip_id: int, send_id: int, position: float) -> None:
        self.send("/strip/send/fader", _strip_id(strip_id), send_id, _finite("position", position))

    def set_send_enable(self, strip_id: int, send_id: int, enabled: bool) -> None:
        self.send("/strip/send/enable", _strip_id(strip_id), send_id, int(bool(enabled)))

    def sends(self, strip_id: int) -> None:
        self.send("/strip/sends", _strip_id(strip_id))

    def receives(self, strip_id: int) -> None:
        self.send("/strip/receives", _strip_id(strip_id))

    # --- master / monitor ---
    def master(self, control: str, *args: OscArg) -> None:
        """Send ``/master/<control> [args...]``."""
        if not control:
            raise ValueError("master control must not be empty")
        self.send(f"/master/{control}", *args)

    def set_master_gain(self, gain_db: float) -> None:
        self.master("gain", _finite("gain_db", gain_db))

    def set_master_fader(self, position: float) -> None:
        self.master("fader", _finite("position", position))

    def set_master_mute(self, enabled: bool) -> None:
        self.master("mute", int(bool(enabled)))

    def set_master_solo(self, enabled: bool) -> None:
        self.master("solo", int(bool(enabled)))

    def master_control(self, control: str, *args: OscArg) -> None:
        self.master(control, *args)

    def monitor(self, control: str, *args: OscArg) -> None:
        """Send ``/monitor/<control> [args...]`` (mute/dim/mono or strip controls)."""
        if not control:
            raise ValueError("monitor control must not be empty")
        self.send(f"/monitor/{control}", *args)

    def set_monitor_mute(self, enabled: bool) -> None:
        self.monitor("mute", int(bool(enabled)))

    def set_monitor_dim(self, enabled: bool) -> None:
        self.monitor("dim", int(bool(enabled)))

    def set_monitor_mono(self, enabled: bool) -> None:
        self.monitor("mono", int(bool(enabled)))

    # --- selected strip ---
    def select(self, control: str, *args: OscArg) -> None:
        """Send ``/select/<control> [args...]``."""
        if not control:
            raise ValueError("select control must not be empty")
        self.send(f"/select/{control}", *args)

    def select_previous(self) -> None:
        self.send("/select/previous")

    def select_next(self) -> None:
        self.send("/select/next")

    def select_expand(self, enabled: bool) -> None:
        self.select("expand", int(bool(enabled)))

    def select_send_gain(self, send_id: int, gain_db: float) -> None:
        self.select("send_gain", send_id, _finite("gain_db", gain_db))

    def select_send_fader(self, send_id: int, position: float) -> None:
        self.select("send_fader", send_id, _finite("position", position))

    def select_send_enable(self, send_id: int, enabled: bool) -> None:
        self.select("send_enable", send_id, int(bool(enabled)))

    def select_master_send_enable(self, enabled: bool) -> None:
        self.select("master_send_enable", int(bool(enabled)))

    def select_send_page(self, page: float) -> None:
        self.select("send_page", _finite("page", page))

    def select_plug_page(self, page: float) -> None:
        self.select("plug_page", _finite("page", page))

    def select_plugin(self, delta: float) -> None:
        self.select("plugin", _finite("delta", delta))

    def select_plugin_activate(self, enabled: bool) -> None:
        self.select("plugin/activate", float(int(bool(enabled))))

    def select_plugin_parameter(
        self, param_id: int, value: float, plugin_id: int | None = None
    ) -> None:
        args: list[OscArg] = [param_id, _finite("value", value)]
        if plugin_id is not None:
            args = [plugin_id, *args]
        self.send("/select/plugin/parameter", *args)

    def select_plugin_parameter_inline(
        self, param_id: int, value: float, plugin_id: int | None = None
    ) -> None:
        path = (
            f"/select/plugin/parameter/{plugin_id}/{param_id}"
            if plugin_id is not None
            else f"/select/plugin/parameter/{param_id}"
        )
        self.send(path, _finite("value", value))

    def select_pan_elevation(self, value: float) -> None:
        self.select("pan_elevation_position", _finite("value", value))

    def select_pan_frontback(self, value: float) -> None:
        self.select("pan_frontback_position", _finite("value", value))

    def select_pan_lfe(self, value: float) -> None:
        self.select("pan_lfe_control", _finite("value", value))

    def select_comp_enable(self, value: float) -> None:
        self.select("comp_enable", _finite("value", value))

    def select_comp_threshold(self, value: float) -> None:
        self.select("comp_threshold", _finite("value", value))

    def select_comp_mode(self, value: float) -> None:
        self.select("comp_mode", _finite("value", value))

    def select_comp_makeup(self, value: float) -> None:
        self.select("comp_makeup", _finite("value", value))

    def select_eq_enable(self, value: float) -> None:
        self.select("eq_enable", _finite("value", value))

    def select_eq_hpf(
        self, *, freq: float | None = None, enable: float | None = None, slope: float | None = None
    ) -> None:
        if not _exactly_one(freq, enable, slope):
            raise ValueError("select_eq_hpf needs exactly one of freq, enable, slope")
        if freq is not None:
            self.select("eq_hpf/freq", _finite("freq", freq))
        elif enable is not None:
            self.select("eq_hpf/enable", _finite("enable", enable))
        else:
            self.select("eq_hpf/slope", _finite("slope", float(slope or 0)))

    def select_eq_lpf(
        self, *, freq: float | None = None, enable: float | None = None, slope: float | None = None
    ) -> None:
        if not _exactly_one(freq, enable, slope):
            raise ValueError("select_eq_lpf needs exactly one of freq, enable, slope")
        if freq is not None:
            self.select("eq_lpf/freq", _finite("freq", freq))
        elif enable is not None:
            self.select("eq_lpf/enable", _finite("enable", enable))
        else:
            self.select("eq_lpf/slope", _finite("slope", float(slope or 0)))

    def select_eq(self, band: int | str, kind: str, value: float) -> None:
        self.select(f"eq_{kind}/{band}", _finite(f"eq {kind}", value))

    def select_add_personal_send(self, name: str) -> None:
        self.select("add_personal_send", name)

    def select_add_fldbck_send(self, name: str) -> None:
        self.select("add_fldbck_send", name)

    def select_group(self, prop: str, value: bool | int) -> None:
        allowed = {
            "enable",
            "gain",
            "relative",
            "mute",
            "solo",
            "recenable",
            "select",
            "active",
            "color",
            "monitoring",
        }
        if prop not in allowed:
            raise ValueError(f"unknown select group property: {prop!r}")
        self.send(f"/select/group/{prop}", int(bool(value)))

    def select_group_query(self, prop: str) -> None:
        allowed = {
            "enable",
            "gain",
            "relative",
            "mute",
            "solo",
            "recenable",
            "select",
            "active",
            "color",
            "monitoring",
        }
        if prop not in allowed:
            raise ValueError(f"unknown select group property: {prop!r}")
        self.send(f"/select/group/{prop}")

    def select_send_gain_at(self, index: int, gain_db: float) -> None:
        self.send(f"/select/send_gain/{index}", _finite("gain_db", gain_db))

    def select_send_fader_at(self, index: int, position: float) -> None:
        self.send(f"/select/send_fader/{index}", _finite("position", position))

    def select_send_enable_at(self, index: int, enabled: bool) -> None:
        self.send(f"/select/send_enable/{index}", float(int(bool(enabled))))

    def select_eq_at(self, band: int, kind: str, value: float) -> None:
        if kind not in {"gain", "freq", "q", "shape"}:
            raise ValueError(f"unknown EQ kind: {kind!r}")
        self.send(f"/select/eq_{kind}/{band}", _finite(f"eq {kind}", value))

    def select_spill(self) -> None:
        self.send("/select/spill")

    # --- cue (personal monitor / foldback) ---
    def cue_bus(self, bus_id: int, enabled: bool = True) -> None:
        self.send("/cue/bus", int(bus_id) if enabled else 0)

    def cue_connect(self, enabled: bool = True) -> None:
        self.send("/cue/connect", int(bool(enabled)))

    def cue_connect_output(self, destination: str) -> None:
        self.send("/cue/connect_output", destination)

    def cue_new_bus(self, name: str, dest_1: str = "", dest_2: str = "") -> None:
        if dest_2:
            self.send("/cue/new_bus", name, dest_1, dest_2)
        elif dest_1:
            self.send("/cue/new_bus", name, dest_1)
        else:
            self.send("/cue/new_bus", name)

    def cue_new_send(self, route_name: str) -> None:
        self.send("/cue/new_send", route_name)

    def cue_next_bus(self) -> None:
        self.send("/cue/next_bus")

    def cue_previous_bus(self) -> None:
        self.send("/cue/previous_bus")

    def cue_send_fader(self, index: int, value: float) -> None:
        self.send(f"/cue/send/fader/{index}", _finite("value", value))

    def cue_send_enable(self, index: int, value: float) -> None:
        self.send(f"/cue/send/enable/{index}", _finite("value", value))

    def cue_fader(self, value: float) -> None:
        self.send("/cue/fader", _finite("value", value))

    def cue_mute(self, enabled: bool) -> None:
        self.send("/cue/mute", int(bool(enabled)))

    # --- surface configuration / links ---
    def configure_surface(
        self,
        bank_size: int = 0,
        strip_types: int = 0,
        feedback: int = 0,
        gainmode: int = 0,
        send_page_size: int = 0,
        plugin_page_size: int = 0,
        port: int | None = None,
        linkset: int | None = None,
        linkid: int | None = None,
    ) -> None:
        args: list[OscArg] = [
            bank_size,
            strip_types,
            feedback,
            gainmode,
            send_page_size,
            plugin_page_size,
        ]
        if port is not None:
            args.append(port)
            if linkset is not None:
                args.append(linkset)
                if linkid is not None:
                    args.append(linkid)
        self.send("/set_surface", *args)

    def set_surface_feedback(self, value: int) -> None:
        self.send("/set_surface/feedback", value)

    def set_surface_bank_size(self, value: int) -> None:
        self.send("/set_surface/bank_size", value)

    def set_surface_gainmode(self, value: int) -> None:
        self.send("/set_surface/gainmode", value)

    def set_surface_strip_types(self, value: int) -> None:
        self.send("/set_surface/strip_types", value)

    def set_surface_send_page_size(self, value: int) -> None:
        self.send("/set_surface/send_page_size", value)

    def set_surface_plugin_page_size(self, value: int) -> None:
        self.send("/set_surface/plugin_page_size", value)

    def set_surface_port(self, value: int) -> None:
        self.send("/set_surface/port", value)

    def set_link_bank_size(self, link_set: int, size: int) -> None:
        self.send("/link/bank_size", link_set, size)

    def set_link(self, link_set: int, link_id: int) -> None:
        self.send("/link/set", link_set, link_id)


def _exactly_one(*values: float | None) -> bool:
    return sum(value is not None for value in values) == 1
