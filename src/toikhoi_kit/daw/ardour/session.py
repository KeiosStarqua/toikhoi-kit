"""Read-only Ardour 9 session inspection via its XML session file."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from toikhoi_kit.core import SUPERCLOCK_PER_SECOND

from ._xml import parse_ardour_time, superclocks_to_samples_at, superclocks_to_seconds_at
from .automation import track_automation
from .plugins import PluginInfo, list_plugins
from .regions import RegionInfo, list_regions, region_at_time
from .tracks import TrackInfo, get_track, list_tracks


@dataclass(frozen=True)
class MarkerInfo:
    """A session Location: user marker, range marker or session range."""

    id: int
    name: str
    start_seconds: float
    end_seconds: float
    start_samples: int
    end_samples: int
    flags: tuple[str, ...]

    @property
    def is_mark(self) -> bool:
        return "IsMark" in self.flags

    @property
    def is_range_marker(self) -> bool:
        return "IsRangeMarker" in self.flags

    @property
    def is_session_range(self) -> bool:
        return "IsSessionRange" in self.flags


class ArdourSession:
    """Read-only view over an Ardour ``.ardour`` XML session.

    Accepts a session directory containing ``<dir-name>.ardour`` or the
    ``.ardour`` file directly. No XML is modified.
    """

    def __init__(self, path: str | Path) -> None:
        raw_path = Path(path).expanduser().resolve()
        if not raw_path.exists():
            raise FileNotFoundError(f"Ardour session not found: {path}")
        if raw_path.is_dir():
            candidate = raw_path / f"{raw_path.name}.ardour"
            if not candidate.is_file():
                sessions = sorted(raw_path.glob("*.ardour"))
                if len(sessions) == 1:
                    candidate = sessions[0]
                else:
                    raise FileNotFoundError(
                        f"No Ardour session file {candidate.name} in directory {raw_path}"
                    )
            file_path = candidate
        else:
            file_path = raw_path
        self.file: Path = file_path
        self.session_dir: Path = file_path.parent
        self._tree = ET.parse(file_path)
        self.root: ET.Element = self._tree.getroot()
        if self.root.tag != "Session":
            raise ValueError(f"Not an Ardour session XML (root <{self.root.tag}>): {file_path}")
        try:
            self.sample_rate: int = int(self.root.get("sample-rate", "48000"))
        except ValueError:
            self.sample_rate = 48000
        tempo_map = self.root.find("TempoMap")
        self.superclocks_per_second: int = SUPERCLOCK_PER_SECOND
        if tempo_map is not None:
            try:
                value = int(tempo_map.get("superclocks-per-second", SUPERCLOCK_PER_SECOND))
                if value > 0:
                    self.superclocks_per_second = value
            except ValueError:
                pass
        self.name: str = self.root.get("name") or self.file.stem
        self.bpm: float = self._parse_bpm()
        self.beats_per_bar: int = self._parse_beats_per_bar()

    def _parse_bpm(self) -> float:
        tempo = self.root.find("TempoMap/Tempos/Tempo")
        if tempo is None:
            tempo = self.root.find(".//Tempo")
        if tempo is not None:
            for key in ("npm", "enpm", "bpm", "value"):
                raw = tempo.get(key)
                if raw is None:
                    continue
                try:
                    value = float(raw)
                except ValueError:
                    continue
                if value > 0:
                    return value
        return 120.0

    def _parse_beats_per_bar(self) -> int:
        meter = self.root.find("TempoMap/Meters/Meter")
        if meter is None:
            meter = self.root.find(".//Meter")
        if meter is not None:
            for key in ("divisions-per-bar", "note-value"):
                raw = meter.get(key)
                if raw is None:
                    continue
                try:
                    value = int(raw)
                except ValueError:
                    continue
                if value > 0:
                    return value
        return 4

    def tracks(self) -> list[TrackInfo]:
        """List all routes (Master included) parsed from ``Routes/Route``."""
        return list_tracks(self)

    def track(self, name: str) -> TrackInfo:
        """Look up one track by exact name."""
        return get_track(self, name)

    def regions(self, track: str | None = None) -> list[RegionInfo]:
        """List playlist regions, optionally filtered by track name."""
        return list_regions(self, track=track)

    def region_at_time(
        self, seconds: float, track: str | None = None
    ) -> RegionInfo | None:
        """Return the first region covering timeline ``seconds``."""
        return region_at_time(self, seconds, track=track)

    def locations(self) -> list[MarkerInfo]:
        """List all ``Locations/Location`` entries including the session range."""
        markers: list[MarkerInfo] = []
        sps = self.superclocks_per_second
        sample_rate = self.sample_rate
        for location in self.root.findall("Locations/Location"):
            start_sc = parse_ardour_time(
                location.get("start"),
                bpm=self.bpm,
                superclocks_per_second=sps,
            )
            end_raw = location.get("end")
            end_sc = (
                parse_ardour_time(
                    end_raw, bpm=self.bpm, superclocks_per_second=sps
                )
                if end_raw
                else start_sc
            )
            try:
                location_id = int(location.get("id", "0"))
            except ValueError:
                location_id = 0
            flags = tuple(
                flag.strip()
                for flag in (location.get("flags") or "").split(",")
                if flag.strip()
            )
            markers.append(
                MarkerInfo(
                    id=location_id,
                    name=location.get("name") or "",
                    start_seconds=superclocks_to_seconds_at(start_sc, sps),
                    end_seconds=superclocks_to_seconds_at(end_sc, sps),
                    start_samples=superclocks_to_samples_at(
                        start_sc, sample_rate=sample_rate, superclocks_per_second=sps
                    ),
                    end_samples=superclocks_to_samples_at(
                        end_sc, sample_rate=sample_rate, superclocks_per_second=sps
                    ),
                    flags=flags,
                )
            )
        return markers

    def markers(self) -> list[MarkerInfo]:
        """List user markers (``IsMark``) and section ranges (``IsRangeMarker``)."""
        return [
            marker
            for marker in self.locations()
            if marker.is_mark or marker.is_range_marker
        ]

    def plugins(self, track: str | None = None) -> list[PluginInfo]:
        """Best-effort list of inserted route processors (e.g. LV2 plug-ins)."""
        return list_plugins(self, track=track)

    def automation(
        self, track: str, parameter: str = "gain"
    ) -> list[Any]:
        """Parse stored automation points for a track parameter."""
        return track_automation(self, track, parameter=parameter)

    def inspect(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of the session."""
        tracks = [asdict(track) for track in self.tracks()]
        markers = [asdict(marker) for marker in self.markers()]
        plugins = [asdict(plugin) for plugin in self.plugins()]
        regions = self.regions()
        return {
            "name": self.name,
            "file": str(self.file),
            "session_dir": str(self.session_dir),
            "sample_rate": self.sample_rate,
            "bpm": self.bpm,
            "beats_per_bar": self.beats_per_bar,
            "tracks": tracks,
            "markers": markers,
            "summary": {
                "track_count": len(tracks),
                "region_count": len(regions),
                "marker_count": len(markers),
                "plugin_count": len(plugins),
            },
        }


__all__ = ["ArdourSession", "MarkerInfo"]
