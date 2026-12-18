"""Ardour plug-in scan-path helpers and plugin XML inspection/editing."""

from __future__ import annotations

import math
import os
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

from .plugin_specs import (
    SUPPORTED_PLUGINS,
    PluginParameter,
    PluginSpec,
    resolve_plugin_spec,
)

if TYPE_CHECKING:
    from .session import ArdourSession

PLUGIN_PATH_OPTIONS = {
    "vst3": "plugin-path-vst3",
    "vst": "plugin-path-vst",
    "lxvst": "plugin-path-lxvst",
}


def ardour_config_path() -> Path:
    """Return the Ardour 9 user config path, honoring ``XDG_CONFIG_HOME``."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "ardour9" / "config"


def _atomic_write_text(path: Path, text: str) -> None:
    """Replace a config file atomically, preserving its existing permissions."""
    mode = stat.S_IMODE(path.stat().st_mode)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_name = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except Exception:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


@dataclass(frozen=True)
class PluginPathResult:
    """Outcome of adding a directory to an Ardour plugin scan path."""

    config: Path
    option: str
    path: str
    paths: tuple[str, ...]
    added: bool


@dataclass(frozen=True)
class PluginInfo:
    """An Ardour Processor that is (or looks like) an inserted plug-in."""

    track: str
    processor_id: int
    name: str
    type: str
    unique_id: str | None
    active: bool


# Internal Ardour processors that are not user-inserted plug-ins.
INTERNAL_PROCESSOR_TYPES = frozenset(
    {
        "meter",
        "main-outs",
        "trim",
        "amp",
        "polarity",
        "diskreader",
        "diskwriter",
        "triggerbox",
    }
)


def add_plugin_path(
    folder: str | Path,
    *,
    plugin_format: str = "vst3",
    config_path: str | Path | None = None,
) -> PluginPathResult:
    """Append a folder to an Ardour config plugin path if not already present."""
    if plugin_format not in PLUGIN_PATH_OPTIONS:
        choices = ", ".join(PLUGIN_PATH_OPTIONS)
        raise ValueError(f"unknown plugin format {plugin_format!r}; choose one of: {choices}")
    option = PLUGIN_PATH_OPTIONS[plugin_format]
    target = Path(folder).expanduser().resolve()
    if not target.is_dir():
        raise FileNotFoundError(f"plugin folder not found: {target}")
    path = Path(config_path) if config_path is not None else ardour_config_path()
    if not path.is_file():
        raise FileNotFoundError(f"Ardour config not found: {path}")
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf'(<Option\s+name="{re.escape(option)}"\s+value=")([^"]*)("\s*/>)')
    match = pattern.search(text)
    existing = match.group(2) if match else ""
    entries = [item for item in existing.split(":") if item]
    added = str(target) not in entries
    if added:
        entries.append(str(target))
        value = escape(":".join(entries), {'"': "&quot;"})
        if match:
            text = pattern.sub(lambda m: f"{m.group(1)}{value}{m.group(3)}", text, count=1)
        else:
            option_line = f'    <Option name="{option}" value="{value}"/>\n'
            if "</Config>" not in text:
                raise ValueError(f"Ardour config has no Config section: {path}")
            text = text.replace("</Config>", option_line + "  </Config>", 1)
        _atomic_write_text(path, text)
    return PluginPathResult(
        config=path, option=option, path=str(target), paths=tuple(entries), added=added
    )


def list_plugins(session: ArdourSession, track: str | None = None) -> list[PluginInfo]:
    """List inserted processors (e.g. LV2) found under ``Routes/Route/Processor``.

    Best-effort: internal processors are skipped, and any processor with a
    ``unique-id`` is kept even if its ``type`` is unfamiliar.
    """
    plugins: list[PluginInfo] = []
    for route in session.root.findall("Routes/Route"):
        track_name = route.get("name") or ""
        if track is not None and track_name != track:
            continue
        for processor in route.findall("Processor"):
            ptype = processor.get("type") or ""
            unique_id = processor.get("unique-id")
            if ptype in INTERNAL_PROCESSOR_TYPES and unique_id is None:
                continue
            try:
                processor_id = int(processor.get("id", "0"))
            except ValueError:
                processor_id = 0
            plugins.append(
                PluginInfo(
                    track=track_name,
                    processor_id=processor_id,
                    name=processor.get("name") or "",
                    type=ptype,
                    unique_id=unique_id,
                    active=processor.get("active", "1") != "0",
                )
            )
    return plugins


class _IdAllocator:
    """Monotonic Ardour XML id allocator seeded above every numeric id."""

    def __init__(self, root: ET.Element) -> None:
        highest = 0
        raw_counter = root.get("id-counter", "0")
        if raw_counter.lstrip("-").isdigit():
            highest = max(highest, int(raw_counter))
        for element in root.iter():
            for attr in ("id", "audio-playlist", "orig-track-id"):
                value = element.get(attr)
                if value and value.lstrip("-").isdigit():
                    highest = max(highest, int(value))
        self.next_id = highest + 1

    def allocate(self) -> str:
        value = str(self.next_id)
        self.next_id += 1
        return value


def _resolve_edit_target(session: ArdourSession | str | Path) -> tuple[ET.Element, Path]:
    from .alignment_writer import _resolve_session

    root, file, _, _ = _resolve_session(session)
    if file is None:
        raise ValueError("an Ardour session file path or ArdourSession is required")
    return root, file


def _write_session_root(file: Path, root: ET.Element) -> None:
    from .alignment_writer import atomic_write_bytes, serialize_session_xml

    atomic_write_bytes(file, serialize_session_xml(root))


def _find_route(root: ET.Element, track: str) -> ET.Element:
    for route in root.findall("Routes/Route"):
        if route.get("name") == track:
            return route
    raise KeyError(f"Track not found in Ardour session: {track!r}")


def _format_number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError(f"plugin parameter value must be finite, got {value!r}")
    return f"{value:.10g}"


def _normalize_parameter_value(param: PluginParameter, value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _format_number(value)
    text = str(value).strip()
    if param.is_toggle:
        lowered = text.lower()
        if lowered in {"1", "true", "on", "yes", "enable", "enabled"}:
            return "1"
        if lowered in {"0", "false", "off", "no", "disable", "disabled"}:
            return "0"
        raise ValueError(
            f"parameter {param.symbol!r} is a toggle; expected true/false or 0/1, got {value!r}"
        )
    if text.lower().endswith("db"):
        try:
            db = float(text[:-2].strip())
        except ValueError as exc:
            raise ValueError(f"invalid dB value for {param.symbol!r}: {value!r}") from exc
        return _format_number(10.0 ** (db / 20.0))
    return text


def _parameter_values(spec: PluginSpec, params: Mapping[Any, Any] | None) -> dict[str, str]:
    values = {
        param.symbol: _normalize_parameter_value(param, param.default) for param in spec.parameters
    }
    if not params:
        return values
    by_symbol = {param.symbol: param for param in spec.parameters}
    by_name = {param.name: param for param in spec.parameters}
    by_port = {param.port: param for param in spec.parameters}
    for raw_key, raw_value in params.items():
        key = str(raw_key).strip()
        param = by_symbol.get(key) or by_name.get(key)
        if param is None and key.lstrip("-").isdigit():
            param = by_port.get(int(key))
        if param is None:
            available = ", ".join(p.symbol for p in spec.parameters) or "none"
            raise ValueError(
                f"unknown parameter {raw_key!r} for {spec.name}; available: {available}"
            )
        values[param.symbol] = _normalize_parameter_value(param, raw_value)
    return values


def _make_processor(
    spec: PluginSpec,
    display_name: str,
    values: dict[str, str],
    active: bool,
    allocator: _IdAllocator,
) -> ET.Element:
    processor = ET.Element(
        "Processor",
        {
            "id": allocator.allocate(),
            "name": display_name,
            "active": "1" if active else "0",
            "user-latency": "0",
            "use-user-latency": "0",
            "type": "lv2",
            "unique-id": spec.uri,
            "count": "1",
            "custom": "0",
        },
    )
    automation = ET.SubElement(processor, "Automation")
    for param in spec.parameters:
        ET.SubElement(
            automation,
            "AutomationList",
            {
                "automation-id": f"parameter-{param.port}",
                "id": allocator.allocate(),
                "interpolation-style": "Discrete" if param.is_toggle else "Linear",
                "time-domain": "AudioTime",
                "state": "Off",
            },
        )
    for tag in ("ConfiguredInput", "CustomSinks", "ConfiguredOutput"):
        configured = ET.SubElement(processor, tag)
        ET.SubElement(configured, "Channels", {"type": "audio", "count": str(spec.channels)})
    ET.SubElement(processor, "PresetOutput")
    input_map = ET.SubElement(processor, "InputMap-0")
    output_map = ET.SubElement(processor, "OutputMap-0")
    for channel in range(spec.channels):
        ET.SubElement(
            input_map,
            "Channelmap",
            {"type": "audio", "from": str(channel), "to": str(channel)},
        )
        ET.SubElement(
            output_map,
            "Channelmap",
            {"type": "audio", "from": str(channel), "to": str(channel)},
        )
    ET.SubElement(processor, "ThruMap")
    lv2 = ET.SubElement(
        processor,
        "lv2",
        {
            "last-preset-uri": "",
            "last-preset-label": "",
            "parameter-changed-since-last-preset": "0",
        },
    )
    for param in spec.parameters:
        ET.SubElement(lv2, "Port", {"symbol": param.symbol, "value": values[param.symbol]})
    for param in spec.parameters:
        ET.SubElement(
            processor,
            "Controllable",
            {
                "name": param.name,
                "id": allocator.allocate(),
                "flags": param.flags,
                "value": values[param.symbol],
                "parameter": str(param.port),
                "symbol": param.symbol,
            },
        )
    return processor


def _default_insert_index(route: ET.Element) -> int:
    children = list(route)
    processor_indices = [index for index, child in enumerate(children) if child.tag == "Processor"]
    if not processor_indices:
        return len(children)
    normal = [
        index
        for index in processor_indices
        if children[index].get("type") not in ("meter", "main-outs")
    ]
    if normal:
        return normal[-1] + 1
    return processor_indices[0]


def add_plugin(
    session: ArdourSession | str | Path,
    track: str,
    plugin: str | PluginSpec,
    *,
    name: str | None = None,
    params: Mapping[Any, Any] | None = None,
    active: bool = True,
    replace: bool = False,
) -> PluginInfo:
    """Insert a supported LV2 plugin into a route's ``Processor`` chain.

    Edits the session XML atomically, allocating ids above every existing id
    and advancing ``id-counter``. New processors go after the route's existing
    processors and before its meter/main-outs processors. Values ending in
    ``dB`` are converted to linear amplitude. Same-name processors require
    ``replace=True`` and are replaced in place.
    """
    root, file = _resolve_edit_target(session)
    route = _find_route(root, track)
    spec = resolve_plugin_spec(plugin)
    display_name = (name if name is not None else spec.name).strip()
    if not display_name:
        raise ValueError("plugin display name must not be empty")
    values = _parameter_values(spec, params)
    allocator = _IdAllocator(root)
    existing = [
        processor
        for processor in route.findall("Processor")
        if processor.get("name") == display_name
    ]
    if existing and not replace:
        raise ValueError(
            f"plugin {display_name!r} already exists on track {track!r}; "
            "pass replace=True or a different name"
        )
    if existing:
        insert_at = list(route).index(existing[0])
        for processor in existing:
            route.remove(processor)
    else:
        insert_at = _default_insert_index(route)
    processor = _make_processor(spec, display_name, values, active, allocator)
    route.insert(insert_at, processor)
    root.set("id-counter", str(allocator.next_id))
    _write_session_root(file, root)
    return PluginInfo(
        track=track,
        processor_id=int(processor.get("id", "0")),
        name=display_name,
        type="lv2",
        unique_id=spec.uri,
        active=bool(active),
    )


def remove_plugin(
    session: ArdourSession | str | Path,
    track: str,
    plugin: str | int,
) -> PluginInfo:
    """Remove a route processor by display name or numeric processor id."""
    root, file = _resolve_edit_target(session)
    route = _find_route(root, track)
    target: ET.Element | None = None
    for processor in route.findall("Processor"):
        if isinstance(plugin, int) or str(plugin).lstrip("-").isdigit():
            matched = processor.get("id") == str(plugin)
        else:
            matched = processor.get("name") == str(plugin)
        if matched:
            target = processor
            break
    if target is None:
        raise KeyError(f"plugin not found on track {track!r}: {plugin!r}")
    info = PluginInfo(
        track=track,
        processor_id=int(target.get("id", "0")),
        name=target.get("name") or "",
        type=target.get("type") or "",
        unique_id=target.get("unique-id"),
        active=target.get("active", "1") != "0",
    )
    route.remove(target)
    _write_session_root(file, root)
    return info


__all__ = [
    "SUPPORTED_PLUGINS",
    "PluginInfo",
    "PluginParameter",
    "PluginPathResult",
    "PluginSpec",
    "add_plugin",
    "add_plugin_path",
    "ardour_config_path",
    "list_plugins",
    "remove_plugin",
    "resolve_plugin_spec",
]
