"""Parse Ardour gain automation and convert points to XML-ready form."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from toikhoi_kit.core import SUPERCLOCK_PER_SECOND, AutomationPoint
from toikhoi_kit.core import seconds_to_superclocks as _seconds_to_superclocks

from ._xml import parse_ardour_time

if TYPE_CHECKING:
    from .session import ArdourSession

PointLike = AutomationPoint | tuple[float, float]


def parse_automation_events(
    text: str,
    *,
    bpm: float | None = None,
    superclocks_per_second: int = SUPERCLOCK_PER_SECOND,
) -> list[AutomationPoint]:
    """Parse ``AutomationList/events`` text (``a<superclocks> <value>`` lines)."""
    points: list[AutomationPoint] = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            superclocks = parse_ardour_time(
                parts[0], bpm=bpm, superclocks_per_second=superclocks_per_second
            )
            value = float(parts[1])
        except ValueError:
            continue
        points.append(
            AutomationPoint(
                time=superclocks / superclocks_per_second,
                value=value,
            )
        )
    points.sort(key=lambda point: point.time)
    return points


def track_automation(
    session: ArdourSession, track: str, parameter: str = "gain"
) -> list[AutomationPoint]:
    """Return parsed automation points for a track parameter.

    Looks for the first non-empty ``AutomationList`` with matching
    ``automation-id`` under the Route (including inside its Processors, e.g.
    the ``gain`` list of the amp processor). Returns ``[]`` when none exists.
    """
    for route in session.root.findall("Routes/Route"):
        if route.get("name") != track:
            continue
        for automation in route.iter("AutomationList"):
            if automation.get("automation-id") != parameter:
                continue
            events = automation.find("events")
            text = events.text if events is not None and events.text else ""
            if not text.strip():
                continue
            return parse_automation_events(
                text,
                bpm=session.bpm,
                superclocks_per_second=session.superclocks_per_second,
            )
        return []
    return []


def _time_value(point: PointLike) -> tuple[float, float]:
    if isinstance(point, AutomationPoint):
        return float(point.time), float(point.value)
    return float(point[0]), float(point[1])


def automation_to_superclocks(
    points: Iterable[PointLike],
) -> list[tuple[int, float]]:
    """Convert ``(time_seconds, value)`` points to ``(superclocks, value)``."""
    return [
        (_seconds_to_superclocks(time_seconds), value)
        for time_seconds, value in (_time_value(point) for point in points)
    ]


def automation_events_text(points: Iterable[PointLike]) -> str:
    """Render points as Ardour ``AutomationList`` events text."""
    return "\n".join(
        f"a{superclocks} {value}"
        for superclocks, value in automation_to_superclocks(points)
    )


def automation_xml_dict(
    points: Iterable[PointLike],
    *,
    automation_id: str = "gain",
    interpolation_style: str = "Linear",
    time_domain: str = "AudioTime",
    state: str = "Off",
) -> dict[str, Any]:
    """Build an XML-ready automation dict with attributes and event text."""
    return {
        "automation-id": automation_id,
        "interpolation-style": interpolation_style,
        "time-domain": time_domain,
        "state": state,
        "events": automation_to_superclocks(points),
        "events_text": automation_events_text(points),
    }
