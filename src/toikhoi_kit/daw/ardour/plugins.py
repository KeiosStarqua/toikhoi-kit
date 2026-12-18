"""Best-effort read-only inspection of Ardour route processors/plugins."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .session import ArdourSession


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
