"""DAW-agnostic song arrangement model, YAML config and diffing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from toikhoi_kit.core import ArrangementIR, TempoMap


@dataclass
class Section:
    """A named, fixed-length part of a song with tracks and automation."""

    name: str
    bars: int
    tracks: list[str] = field(default_factory=list)
    automation: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("section name must be a non-empty string")
        if not isinstance(self.bars, int) or isinstance(self.bars, bool) or self.bars <= 0:
            raise ValueError(f"section {self.name!r}: bars must be a positive integer")
        self.tracks = list(self.tracks)
        self.automation = [dict(p) for p in self.automation]

    def add(self, *tracks: str) -> Section:
        """Add track names to this section, deduplicating while preserving order."""
        for track in tracks:
            if not isinstance(track, str) or not track:
                raise ValueError("track names must be non-empty strings")
            if track not in self.tracks:
                self.tracks.append(track)
        return self

    def automate(self, track: str, parameter: str, value: float, bar: float = 0.0) -> Section:
        """Append an automation point at a bar offset (0 = section start)."""
        self.automation.append(
            {"track": track, "parameter": parameter, "value": value, "bar": bar}
        )
        return self


def _fmt(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


class Song:
    """An ordered arrangement of sections on a constant tempo grid."""

    def __init__(
        self,
        name: str | None = None,
        bpm: float = 120.0,
        key: str | None = None,
        beats_per_bar: int = 4,
    ) -> None:
        if not isinstance(bpm, (int, float)) or isinstance(bpm, bool) or bpm <= 0:
            raise ValueError("bpm must be > 0")
        if (
            not isinstance(beats_per_bar, int)
            or isinstance(beats_per_bar, bool)
            or beats_per_bar <= 0
        ):
            raise ValueError("beats_per_bar must be a positive integer")
        self.name = name
        self.bpm = float(bpm)
        self.key = key
        self.beats_per_bar = beats_per_bar
        self._sections: dict[str, Section] = {}

    # ---- construction -------------------------------------------------
    @property
    def sections(self) -> list[Section]:
        return list(self._sections.values())

    @property
    def total_bars(self) -> int:
        return sum(section.bars for section in self._sections.values())

    @property
    def tracks(self) -> list[str]:
        seen: list[str] = []
        for section in self._sections.values():
            for track in section.tracks:
                if track not in seen:
                    seen.append(track)
        return seen

    def add_section(self, name: str, bars: int) -> Section:
        if name in self._sections:
            raise ValueError(f"duplicate section: {name!r}")
        section = Section(name=name, bars=bars)
        self._sections[name] = section
        return section

    def section(self, name: str) -> Section:
        try:
            return self._sections[name]
        except KeyError:
            raise KeyError(f"unknown section: {name!r}") from None

    def _start_bars(self) -> list[tuple[Section, int]]:
        result: list[tuple[Section, int]] = []
        bar = 0
        for section in self._sections.values():
            result.append((section, bar))
            bar += section.bars
        return result

    # ---- IR and serialization ------------------------------------------
    def to_ir(self) -> ArrangementIR:
        tempo = TempoMap(self.bpm, self.beats_per_bar)
        sections: list[dict[str, Any]] = []
        track_sections: dict[str, list[str]] = {}
        for section, start_bar in self._start_bars():
            sections.append(
                {
                    "name": section.name,
                    "bars": section.bars,
                    "start_bar": start_bar,
                    "length_bars": section.bars,
                    "start_time": tempo.bar_time(start_bar),
                    "tracks": list(section.tracks),
                    "automation": [dict(point) for point in section.automation],
                }
            )
            for track in section.tracks:
                track_sections.setdefault(track, []).append(section.name)
        tracks = [{"name": name, "sections": names} for name, names in track_sections.items()]
        return ArrangementIR(
            name=self.name,
            bpm=self.bpm,
            key=self.key,
            beats_per_bar=self.beats_per_bar,
            sections=sections,
            tracks=tracks,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "bpm": self.bpm,
            "key": self.key,
            "beats_per_bar": self.beats_per_bar,
            "sections": [
                {
                    "name": section.name,
                    "bars": section.bars,
                    "tracks": list(section.tracks),
                    "automation": [dict(point) for point in section.automation],
                }
                for section in self._sections.values()
            ],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Song:
        if hasattr(data, "model_dump") and callable(data.model_dump):
            data = data.model_dump()
        if not isinstance(data, Mapping):
            raise ValueError("song data must be a mapping")  # noqa: TRY004
        song = cls(
            name=data.get("name"),
            bpm=data.get("bpm", 120.0),
            key=data.get("key"),
            beats_per_bar=data.get("beats_per_bar", 4),
        )
        raw_sections = data.get("sections") or []
        items: list[dict[str, Any]] = []
        if isinstance(raw_sections, Mapping):
            for section_name, spec in raw_sections.items():
                if not isinstance(spec, Mapping):
                    raise ValueError(f"section {section_name!r}: mapping expected")  # noqa: TRY004
                item = dict(spec)
                item["name"] = section_name
                items.append(item)
        elif isinstance(raw_sections, list):
            for spec in raw_sections:
                if not isinstance(spec, Mapping):
                    raise ValueError("each section entry must be a mapping")  # noqa: TRY004
                items.append(dict(spec))
        else:
            raise ValueError("sections must be a list or mapping")  # noqa: TRY004
        for item in items:
            if "name" not in item or "bars" not in item:
                raise ValueError("each section needs 'name' and 'bars'")
            section = song.add_section(item["name"], item["bars"])
            tracks = item.get("tracks") or []
            if not isinstance(tracks, list):
                raise ValueError(f"section {section.name!r}: tracks must be a list")  # noqa: TRY004
            section.add(*tracks)
            for point in item.get("automation") or []:
                if not isinstance(point, Mapping):
                    raise ValueError(f"section {section.name!r}: automation must be a mapping")  # noqa: TRY004
                if "track" not in point or "value" not in point:
                    raise ValueError(
                        f"section {section.name!r}: automation needs 'track' and 'value'"
                    )
                section.automate(
                    point["track"],
                    point.get("parameter", "gain_db"),
                    point["value"],
                    point.get("bar", 0.0),
                )
        return song

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True)

    @classmethod
    def from_yaml(cls, text: str) -> Song:
        parsed = yaml.safe_load(text)
        if not isinstance(parsed, Mapping):
            raise ValueError("YAML must contain a song mapping")  # noqa: TRY004
        return cls.from_dict(parsed)

    # ---- validation and automation -------------------------------------
    def validate(self) -> list[str]:
        issues: list[str] = []
        if not self._sections:
            issues.append("song has no sections")
        if self.bpm <= 0:
            issues.append("bpm must be > 0")
        if self.beats_per_bar <= 0:
            issues.append("beats_per_bar must be > 0")
        seen: set[str] = set()
        song_tracks = set(self.tracks)
        for section in self._sections.values():
            if section.name in seen:
                issues.append(f"duplicate section {section.name!r}")
            seen.add(section.name)
            if not isinstance(section.bars, int) or section.bars <= 0:
                issues.append(f"section {section.name!r}: bars must be > 0")
            for point in section.automation:
                track = point.get("track")
                if track not in song_tracks:
                    issues.append(
                        f"section {section.name!r}: automation references unknown track {track!r}"
                    )
                elif track not in section.tracks:
                    issues.append(
                        f"warning: section {section.name!r}: automation references track "
                        f"{track!r} not in section"
                    )
                bar = point.get("bar", 0.0)
                if not isinstance(bar, (int, float)) or isinstance(bar, bool):
                    issues.append(f"section {section.name!r}: automation bar must be numeric")
                elif bar < 0 or bar > section.bars:
                    issues.append(
                        f"section {section.name!r}: automation bar {bar} out of range"
                    )
        return issues

    def validate_or_raise(self) -> None:
        issues = self.validate()
        if issues:
            raise ValueError("; ".join(issues))

    def automation_for(self, track: str) -> list[dict[str, Any]]:
        tempo = TempoMap(self.bpm, self.beats_per_bar)
        points: list[dict[str, Any]] = []
        for section, start_bar in self._start_bars():
            for point in section.automation:
                if point.get("track") != track:
                    continue
                bar = float(point.get("bar", 0.0))
                points.append(
                    {
                        "time": tempo.bar_time(start_bar + bar),
                        "parameter": point.get("parameter", "gain_db"),
                        "value": float(point.get("value", 0.0)),
                    }
                )
        points.sort(key=lambda point: point["time"])
        return points


def load_song(path: str | Path) -> Song:
    """Load a song from a YAML (or JSON) file."""
    return Song.from_yaml(Path(path).read_text(encoding="utf-8"))


def save_song(song: Song, path: str | Path) -> Path:
    """Write a song to a YAML file, creating parent directories."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(song.to_yaml(), encoding="utf-8")
    return out


def _as_song(value: Song | ArrangementIR | Mapping[str, Any]) -> Song:
    if isinstance(value, Song):
        return value
    if isinstance(value, ArrangementIR):
        return Song.from_dict(value.model_dump())
    if isinstance(value, Mapping):
        return Song.from_dict(value)
    raise TypeError(f"expected Song, ArrangementIR or mapping, got {type(value).__name__}")


def _norm_automation(points: list[dict[str, Any]]) -> list[tuple[Any, Any, float, Any]]:
    normalized = []
    for point in points:
        bar = point.get("bar", 0.0)
        try:
            bar_f = float(bar)
        except (TypeError, ValueError):
            bar_f = 0.0
        normalized.append(
            (
                point.get("track"),
                point.get("parameter", "gain_db"),
                bar_f,
                point.get("value"),
            )
        )
    return normalized


def _diff_automation(section_name: str, old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[str]:
    old_norm = _norm_automation(old)
    new_norm = _norm_automation(new)
    if old_norm == new_norm:
        return []
    old_map: dict[tuple[Any, Any, float], Any] = {}
    new_map: dict[tuple[Any, Any, float], Any] = {}
    for track, param, bar, value in old_norm:
        old_map[(track, param, bar)] = value
    for track, param, bar, value in new_norm:
        new_map[(track, param, bar)] = value
    changes: list[str] = []
    for (track, param, bar), value in old_map.items():
        if (track, param, bar) not in new_map:
            changes.append(
                f"section {section_name!r}: automation removed "
                f"{track}.{param}@bar {_fmt(bar)} = {_fmt(value)}"
            )
    for (track, param, bar), value in new_map.items():
        if (track, param, bar) not in old_map:
            changes.append(
                f"section {section_name!r}: automation added "
                f"{track}.{param}@bar {_fmt(bar)} = {_fmt(value)}"
            )
    for (track, param, bar), value in old_map.items():
        if (track, param, bar) in new_map and new_map[(track, param, bar)] != value:
            changes.append(
                f"section {section_name!r}: automation {track}.{param}@bar {_fmt(bar)}: "
                f"{_fmt(value)} -> {_fmt(new_map[(track, param, bar)])}"
            )
    return changes


def diff_arrangements(
    a: Song | ArrangementIR | Mapping[str, Any],
    b: Song | ArrangementIR | Mapping[str, Any],
) -> list[str]:
    """Return deterministic human-readable differences between two arrangements."""
    old = _as_song(a)
    new = _as_song(b)
    changes: list[str] = []
    if abs(old.bpm - new.bpm) > 1e-9:
        changes.append(f"bpm: {_fmt(old.bpm)} -> {_fmt(new.bpm)}")
    if old.key != new.key:
        changes.append(f"key: {old.key} -> {new.key}")
    if old.beats_per_bar != new.beats_per_bar:
        changes.append(f"beats_per_bar: {old.beats_per_bar} -> {new.beats_per_bar}")

    old_names = [section.name for section in old.sections]
    new_names = [section.name for section in new.sections]
    old_set = set(old_names)
    new_set = set(new_names)
    for name in old_names:
        if name not in new_set:
            changes.append(f"section {name!r} removed")
    for name in new_names:
        if name not in old_set:
            changes.append(f"section {name!r} added")
    for section in old.sections:
        if section.name not in new_set:
            continue
        other = new.section(section.name)
        if section.bars != other.bars:
            changes.append(
                f"section {section.name!r}: bars {section.bars} -> {other.bars}"
            )
        added_tracks = [track for track in other.tracks if track not in section.tracks]
        removed_tracks = [track for track in section.tracks if track not in other.tracks]
        if added_tracks:
            changes.append(f"section {section.name!r}: tracks added {added_tracks}")
        if removed_tracks:
            changes.append(f"section {section.name!r}: tracks removed {removed_tracks}")
        changes.extend(_diff_automation(section.name, section.automation, other.automation))
    return changes
