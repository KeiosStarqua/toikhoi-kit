"""Ardour session inspection, automation helpers and non-interactive render."""

from ._xml import parse_ardour_length, parse_ardour_time
from .automation import (
    automation_events_text,
    automation_to_superclocks,
    automation_xml_dict,
    parse_automation_events,
    track_automation,
)
from .plugins import PluginInfo, list_plugins
from .regions import RegionInfo, list_regions, region_at_time
from .render import ALLOWED_BITS, RenderError, render_command, render_session
from .session import ArdourSession, MarkerInfo
from .tracks import TrackInfo, get_track, list_tracks

__all__ = [
    "ALLOWED_BITS",
    "ArdourSession",
    "MarkerInfo",
    "PluginInfo",
    "RegionInfo",
    "RenderError",
    "TrackInfo",
    "automation_events_text",
    "automation_to_superclocks",
    "automation_xml_dict",
    "get_track",
    "list_plugins",
    "list_regions",
    "list_tracks",
    "parse_ardour_length",
    "parse_ardour_time",
    "parse_automation_events",
    "region_at_time",
    "render_command",
    "render_session",
    "track_automation",
]
