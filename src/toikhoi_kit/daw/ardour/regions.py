"""Read-only Ardour playlist region parsing."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._xml import (
    parse_ardour_length,
    parse_ardour_time,
    superclocks_to_samples_at,
    superclocks_to_seconds_at,
)

if TYPE_CHECKING:
    from .session import ArdourSession


@dataclass(frozen=True)
class RegionInfo:
    """One playlist Region with source offset, timeline position and length."""

    id: int
    name: str
    track: str | None
    playlist_id: int | None
    kind: str
    start_seconds: float
    start_samples: int
    position_seconds: float
    position_samples: int
    length_seconds: float
    length_samples: int
    muted: bool
    gain: float
    source_ids: tuple[str, ...]


def _source_ids(region: ET.Element) -> tuple[str, ...]:
    indexed: list[tuple[int, str]] = []
    for key, value in region.attrib.items():
        if key.startswith("source-"):
            suffix = key[len("source-") :]
            try:
                indexed.append((int(suffix), value))
            except ValueError:
                continue
    indexed.sort(key=lambda item: item[0])
    return tuple(value for _, value in indexed)


def list_regions(session: ArdourSession, track: str | None = None) -> list[RegionInfo]:
    """List regions across playlists, optionally filtered to one track name."""
    root = session.root
    track_names: dict[int, str] = {}
    for info in session.tracks():
        track_names[info.id] = info.name
    sps = session.superclocks_per_second
    sample_rate = session.sample_rate
    bpm = session.bpm
    regions: list[RegionInfo] = []
    for playlist in root.findall("Playlists/Playlist"):
        raw_track_id = playlist.get("orig-track-id")
        track_name: str | None = None
        if raw_track_id is not None:
            try:
                track_name = track_names.get(int(raw_track_id))
            except ValueError:
                track_name = None
        if track_name is None:
            name = playlist.get("name") or ""
            track_name = name.rsplit(".", 1)[0] if "." in name else name or None
        if track is not None and track_name != track:
            continue
        playlist_id: int | None
        try:
            playlist_id = int(playlist.get("id", "0"))
        except ValueError:
            playlist_id = None
        for region in playlist.findall("Region"):
            start_sc = parse_ardour_time(
                region.get("start"),
                bpm=bpm,
                superclocks_per_second=sps,
            )
            length_sc, position_sc = parse_ardour_length(
                region.get("length"),
                bpm=bpm,
                superclocks_per_second=sps,
            )
            if position_sc is None:
                position_sc = 0
            try:
                region_id = int(region.get("id", "0"))
            except ValueError:
                region_id = 0
            try:
                gain = float(region.get("scale-amplitude", "1"))
            except ValueError:
                gain = 1.0
            sources = _source_ids(region)
            regions.append(
                RegionInfo(
                    id=region_id,
                    name=region.get("name") or "",
                    track=track_name,
                    playlist_id=playlist_id,
                    kind=region.get("type") or ("audio" if sources else "unknown"),
                    start_seconds=superclocks_to_seconds_at(start_sc, sps),
                    start_samples=superclocks_to_samples_at(
                        start_sc, sample_rate=sample_rate, superclocks_per_second=sps
                    ),
                    position_seconds=superclocks_to_seconds_at(position_sc, sps),
                    position_samples=superclocks_to_samples_at(
                        position_sc, sample_rate=sample_rate, superclocks_per_second=sps
                    ),
                    length_seconds=superclocks_to_seconds_at(length_sc, sps),
                    length_samples=superclocks_to_samples_at(
                        length_sc, sample_rate=sample_rate, superclocks_per_second=sps
                    ),
                    muted=region.get("muted") == "1",
                    gain=gain,
                    source_ids=sources,
                )
            )
    return regions


def region_at_time(
    session: ArdourSession, seconds: float, track: str | None = None
) -> RegionInfo | None:
    """Return the first region whose timeline span contains ``seconds``."""
    for region in list_regions(session, track=track):
        end = region.position_seconds + region.length_seconds
        if region.position_seconds <= seconds < end:
            return region
    return None
