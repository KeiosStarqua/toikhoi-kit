"""Read-only Ardour track (Route) inspection."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .session import ArdourSession


@dataclass(frozen=True)
class TrackInfo:
    """Summary of one Ardour Route (including Master)."""

    id: int
    name: str
    kind: str
    active: bool
    muted: bool
    solo: bool
    gain: float
    gain_db: float | None
    playlist_id: int | None
    playlist_name: str | None
    region_count: int


def _route_kind(route: ET.Element) -> str:
    flags = ""
    presentation = route.find("PresentationInfo")
    if presentation is not None:
        flags = presentation.get("flags") or ""
    tokens = {token.strip() for token in flags.split(",") if token.strip()}
    if "MasterOut" in tokens:
        return "master"
    if "AudioTrack" in tokens:
        return "audio"
    if "MidiTrack" in tokens:
        return "midi"
    if "AudioBus" in tokens or "Bus" in tokens:
        return "bus"
    if "MidiBus" in tokens:
        return "midi-bus"
    if route.get("name") == "Master" and not tokens:
        return "master"
    return route.get("default-type") or "audio"


def _track_gain(route: ET.Element) -> float:
    for processor in route.findall("Processor"):
        if processor.get("type") != "amp":
            continue
        for control in processor.findall("Controllable"):
            if control.get("name") == "gaincontrol":
                try:
                    return float(control.get("value", "1"))
                except ValueError:
                    return 1.0
    return 1.0


def _is_muted(route: ET.Element) -> bool:
    mute_master = route.find("MuteMaster")
    if mute_master is not None and mute_master.get("muted") == "1":
        return True
    for control in route.findall("Controllable"):
        if control.get("name") == "mute":
            return control.get("value", "0") not in ("0", "")
    return False


def _playlists_by_track(root: ET.Element) -> dict[int, ET.Element]:
    mapping: dict[int, ET.Element] = {}
    for playlist in root.findall("Playlists/Playlist"):
        raw = playlist.get("orig-track-id")
        if raw is None:
            continue
        try:
            mapping[int(raw)] = playlist
        except ValueError:
            continue
    return mapping


def _playlist_for_route(
    route: ET.Element, playlists: dict[int, ET.Element]
) -> ET.Element | None:
    try:
        route_id = int(route.get("id", ""))
    except ValueError:
        route_id = -1
    if route_id in playlists:
        return playlists[route_id]
    name = route.get("name") or ""
    for playlist in playlists.values():
        if playlist.get("name") == f"{name}.1":
            return playlist
    return None


def list_tracks(session: ArdourSession) -> list[TrackInfo]:
    """Return all Routes (Master included) with mute/solo/gain/region counts."""
    root = session.root
    playlists = _playlists_by_track(root)
    tracks: list[TrackInfo] = []
    for route in root.findall("Routes/Route"):
        try:
            route_id = int(route.get("id", "0"))
        except ValueError:
            route_id = 0
        playlist = _playlist_for_route(route, playlists)
        region_count = len(playlist.findall("Region")) if playlist is not None else 0
        playlist_id: int | None = None
        playlist_name: str | None = None
        if playlist is not None:
            try:
                playlist_id = int(playlist.get("id", "0"))
            except ValueError:
                playlist_id = None
            playlist_name = playlist.get("name")
        solo = False
        for control in route.findall("Controllable"):
            if control.get("name") == "solo":
                solo = control.get("value", "0") not in ("0", "")
                break
        gain = _track_gain(route)
        gain_db = 20.0 * math.log10(gain) if gain > 0 else None
        tracks.append(
            TrackInfo(
                id=route_id,
                name=route.get("name") or "",
                kind=_route_kind(route),
                active=route.get("active", "1") != "0",
                muted=_is_muted(route),
                solo=solo,
                gain=gain,
                gain_db=gain_db,
                playlist_id=playlist_id,
                playlist_name=playlist_name,
                region_count=region_count,
            )
        )
    return tracks


def get_track(session: ArdourSession, name: str) -> TrackInfo:
    """Find a track by exact name; raises ``KeyError`` when absent."""
    for track in list_tracks(session):
        if track.name == name:
            return track
    raise KeyError(f"Track not found in Ardour session: {name!r}")
