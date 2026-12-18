"""Ardour user-config helpers and read-only inspection of route plugins."""

from __future__ import annotations

import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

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
