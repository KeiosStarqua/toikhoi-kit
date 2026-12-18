"""Ardour session inspection, copy, automation helpers and non-interactive render."""

from ._xml import parse_ardour_length, parse_ardour_time
from .automation import (
    automation_events_text,
    automation_to_superclocks,
    automation_xml_dict,
    parse_automation_events,
    track_automation,
)
from .copy import copy_session
from .open import OpenError, open_command, open_session
from .plugins import PluginInfo, list_plugins
from .regions import RegionInfo, list_regions, region_at_time
from .registry import ArdourProject, ArdourProjectRegistry, registry_path
from .render import (
    ALLOWED_BITS,
    RenderError,
    render_command,
    render_session,
    timestamp_suffix,
    timestamped_path,
)
from .session import ArdourSession, MarkerInfo
from .tracks import TrackInfo, get_track, list_tracks

__all__ = [
    "ALLOWED_BITS",
    "ArdourProject",
    "ArdourProjectRegistry",
    "ArdourSession",
    "MarkerInfo",
    "OpenError",
    "PluginInfo",
    "RegionInfo",
    "RenderError",
    "TrackInfo",
    "automation_events_text",
    "automation_to_superclocks",
    "automation_xml_dict",
    "copy_session",
    "get_track",
    "list_plugins",
    "list_regions",
    "list_tracks",
    "open_command",
    "open_session",
    "parse_ardour_length",
    "parse_ardour_time",
    "parse_automation_events",
    "region_at_time",
    "registry_path",
    "render_command",
    "render_session",
    "timestamp_suffix",
    "timestamped_path",
    "track_automation",
]
