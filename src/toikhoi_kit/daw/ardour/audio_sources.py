"""Read-only Ardour audio source resolution and timeline region rendering."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from toikhoi_kit.core import AudioBuffer

from ._xml import (
    parse_ardour_length,
    parse_ardour_time,
    superclocks_to_seconds_at,
)
from .session import ArdourSession


@dataclass(frozen=True)
class SourceRef:
    """One Ardour ``<Source>`` entry referenced by a region."""

    id: str
    name: str
    path: str
    source_type: str
    channel: int | None
    channels: int | None = None


@dataclass(frozen=True)
class TimelineRegion:
    """An audio region placed on the session timeline."""

    id: str
    name: str
    source_paths: tuple[str, ...]
    position_sec: float
    source_start_sec: float
    duration_sec: float
    sample_rate: int
    channels: int
    muted: bool
    locked: bool
    playback_start: float | None = None
    length_stretch: float = 1.0


def _as_session(session_or_path: ArdourSession | str | Path) -> ArdourSession:
    if isinstance(session_or_path, ArdourSession):
        return session_or_path
    return ArdourSession(session_or_path)


def _audio_dir(session: ArdourSession) -> Path:
    interchange = session.session_dir / "interchange"
    candidates = [interchange / session.name / "audiofiles"]
    if session.session_dir.name != session.name:
        candidates.append(interchange / session.session_dir.name / "audiofiles")
    for option in session.root.findall("Config/Option"):
        if option.get("name") == "audio-search-path" and option.get("value"):
            candidates.append(Path(option.get("value", "")))
            break
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def _source_map(session: ArdourSession) -> dict[str, ET.Element]:
    mapping: dict[str, ET.Element] = {}
    for source in session.root.findall("Sources/Source"):
        source_id = source.get("id")
        if source_id is not None:
            mapping[source_id] = source
    if not mapping:
        for source in session.root.findall(".//Sources/Source"):
            source_id = source.get("id")
            if source_id is not None:
                mapping[source_id] = source
    return mapping


def _parse_bool(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"invalid integer attribute: {value!r}") from exc
    return parsed


def _region_source_ids(region: ET.Element) -> tuple[str, ...]:
    indexed: list[tuple[int, str]] = []
    for key, value in region.attrib.items():
        if not key.startswith("source-"):
            continue
        suffix = key[len("source-") :]
        try:
            order = int(suffix)
        except ValueError:
            continue
        indexed.append((order, value))
    indexed.sort(key=lambda item: item[0])
    return tuple(value for _, value in indexed)


def _validate_region_supported(region: ET.Element) -> float:
    """Reject warped/stretched/beat-domain regions; return identity stretch."""
    length_stretch = 1.0
    time_domain = region.get("time-domain")
    if time_domain and time_domain.strip().lower() not in {
        "audio",
        "audiotime",
        "audio-time",
    }:
        raise ValueError(f"unsupported region time domain: {time_domain!r}")
    for key, value in region.attrib.items():
        lower = key.strip().lower()
        text = (value or "").strip().lower()
        if "stretch" in lower:
            try:
                stretch = float(value)
            except ValueError as exc:
                raise ValueError(
                    f"unsupported region warp/stretch mapping: {key}={value!r}"
                ) from exc
            if abs(stretch - 1.0) > 1e-9:
                raise ValueError(f"unsupported region warp/stretch mapping: {key}={value!r}")
            length_stretch = stretch
            continue
        if "warp" in lower:
            if text in {"", "0", "false", "off", "no", "none"}:
                continue
            raise ValueError(f"unsupported region warp/stretch mapping: {key}={value!r}")
        if lower in {"time-stretch", "tempo-map", "mapping"} and text not in {
            "",
            "0",
            "false",
            "off",
            "no",
            "none",
        }:
            raise ValueError(f"unsupported region warp/stretch mapping: {key}={value!r}")
    for child in region:
        tag = child.tag.strip().lower()
        if tag in {"warp", "stretch", "tempo", "tempo-map", "mapping", "stretch-info"}:
            raise ValueError(f"unsupported region warp/stretch mapping: element <{child.tag}>")
    return length_stretch


def _source_ref(
    session: ArdourSession,
    source_id: str,
    source_map: dict[str, ET.Element],
    audio_dir: Path,
) -> SourceRef:
    source = source_map.get(str(source_id))
    if source is None:
        raise ValueError(f"region references unknown source id: {source_id!r}")
    source_type = (source.get("type") or "audio").strip().lower()
    name = source.get("name") or ""
    if not name and source_type == "audio":
        raise ValueError(f"audio source {source_id!r} has no name")
    path = str(audio_dir / name) if name else ""
    channel = _parse_int(source.get("channel"))
    channels_raw = source.get("channels")
    channels = _parse_int(channels_raw) if channels_raw is not None else None
    return SourceRef(
        id=str(source_id),
        name=name,
        path=path,
        source_type=source_type,
        channel=channel,
        channels=channels,
    )


def _iter_playlist_regions(
    session: ArdourSession,
) -> Iterator[tuple[str | None, ET.Element]]:
    track_names = {track.id: track.name for track in session.tracks()}
    for playlist in session.root.findall("Playlists/Playlist"):
        track_name: str | None = None
        raw_track_id = playlist.get("orig-track-id")
        if raw_track_id is not None:
            try:
                track_name = track_names.get(int(raw_track_id))
            except ValueError:
                track_name = None
        if track_name is None:
            name = playlist.get("name") or ""
            track_name = name.rsplit(".", 1)[0] if "." in name else name or None
        for region in playlist.findall("Region"):
            yield track_name, region


def _parse_region(
    session: ArdourSession,
    track_name: str | None,
    region: ET.Element,
    source_map: dict[str, ET.Element],
    audio_dir: Path,
) -> tuple[TimelineRegion, tuple[SourceRef, ...]] | None:
    del track_name
    length_stretch = _validate_region_supported(region)
    source_ids = _region_source_ids(region)
    kind = (region.get("type") or ("audio" if source_ids else "unknown")).strip().lower()
    if kind != "audio":
        return None
    if not source_ids:
        name = region.get("name") or region.get("id") or "?"
        raise ValueError(f"audio region {name!r} has no audio sources")
    sps = session.superclocks_per_second
    bpm = session.bpm if session.bpm > 0 else 120.0
    start_sc = parse_ardour_time(region.get("start"), bpm=bpm, superclocks_per_second=sps)
    length_sc, position_sc = parse_ardour_length(
        region.get("length"), bpm=bpm, superclocks_per_second=sps
    )
    if position_sc is None:
        position_sc = 0
    refs: list[SourceRef] = []
    for source_id in source_ids:
        ref = _source_ref(session, source_id, source_map, audio_dir)
        if ref.source_type == "audio":
            refs.append(ref)
    if not refs:
        name = region.get("name") or region.get("id") or "?"
        raise ValueError(f"audio region {name!r} has no audio sources")
    source_paths = tuple(dict.fromkeys(ref.path for ref in refs))
    duration_sec = superclocks_to_seconds_at(length_sc, sps)
    if duration_sec <= 0:
        name = region.get("name") or region.get("id") or "?"
        raise ValueError(f"audio region {name!r} has non-positive length")
    channels_attr = region.get("channels")
    channels = _parse_int(channels_attr)
    if channels is None:
        channel_indices = [ref.channel for ref in refs if ref.channel is not None]
        channels = (max(channel_indices) + 1) if channel_indices else len(refs)
    if channels <= 0:
        raise ValueError(f"invalid region channel count: {channels_attr!r}")
    locked = _parse_bool(region.get("locked"))
    flags = {flag.strip().lower() for flag in (region.get("flags") or "").split(",")}
    if flags & {"locked", "regionlocked"}:
        locked = True
    playback_raw = region.get("playback-start") or region.get("playback_start")
    playback_start: float | None = None
    if playback_raw:
        try:
            playback_start = (
                superclocks_to_seconds_at(
                    parse_ardour_time(playback_raw, bpm=bpm, superclocks_per_second=sps), sps
                )
                if playback_raw[:1] in {"a", "b"}
                else float(playback_raw)
            )
        except ValueError:
            playback_start = None
    timeline_region = TimelineRegion(
        id=str(region.get("id") or ""),
        name=region.get("name") or "",
        source_paths=source_paths,
        position_sec=superclocks_to_seconds_at(position_sc, sps),
        source_start_sec=superclocks_to_seconds_at(start_sc, sps),
        duration_sec=duration_sec,
        sample_rate=session.sample_rate,
        channels=channels,
        muted=_parse_bool(region.get("muted")),
        locked=locked,
        playback_start=playback_start,
        length_stretch=length_stretch,
    )
    return timeline_region, tuple(refs)


def resolve_track_regions(
    session_or_path: ArdourSession | str | Path, track_name: str
) -> list[TimelineRegion]:
    """Resolve audio regions on ``track_name`` to timeline regions."""
    session = _as_session(session_or_path)
    session.track(track_name)
    source_map = _source_map(session)
    audio_dir = _audio_dir(session)
    regions: list[TimelineRegion] = []
    for track, region in _iter_playlist_regions(session):
        if track != track_name:
            continue
        parsed = _parse_region(session, track, region, source_map, audio_dir)
        if parsed is not None:
            regions.append(parsed[0])
    if not regions:
        raise ValueError(f"track {track_name!r} has no audio regions/sources")
    return regions


def _find_region(session: ArdourSession, region_id: str | int) -> tuple[str | None, ET.Element]:
    target = str(region_id)
    for track, region in _iter_playlist_regions(session):
        if str(region.get("id") or "") == target:
            return track, region
    raise KeyError(f"Region not found in Ardour session: {region_id!r}")


def _load_region(
    session: ArdourSession, region_id: str | int
) -> tuple[TimelineRegion, tuple[SourceRef, ...]]:
    track, region = _find_region(session, region_id)
    source_map = _source_map(session)
    audio_dir = _audio_dir(session)
    parsed = _parse_region(session, track, region, source_map, audio_dir)
    if parsed is None:
        raise ValueError(f"region {region_id!r} is not an audio region")
    return parsed


def resolve_region_sources(
    session_or_path: ArdourSession | str | Path, region_id: str | int
) -> tuple[str, ...]:
    """Resolve unique audio source file paths for a region id."""
    session = _as_session(session_or_path)
    region, _ = _load_region(session, region_id)
    return region.source_paths


def _select_channels(
    buffer: AudioBuffer,
    refs: Sequence[SourceRef],
    desired_channels: int,
) -> np.ndarray:
    if desired_channels > 2:
        raise ValueError(
            f"unsupported region channel count {desired_channels}: only mono/stereo supported"
        )
    indexed = [ref.channel for ref in refs]
    if any(channel is None for channel in indexed):
        if buffer.channels >= desired_channels and all(channel is None for channel in indexed):
            return buffer.data[:desired_channels].copy()
        indices = [
            channel if channel is not None else position for position, channel in enumerate(indexed)
        ]
    else:
        indices = [channel for channel in indexed if channel is not None]
    if len(indices) == 1 and desired_channels == 1:
        selected = indices
    elif len(indices) < desired_channels and buffer.channels >= desired_channels:
        selected = list(range(desired_channels))
    else:
        selected = indices
    for index in selected:
        if index < 0 or index >= buffer.channels:
            raise ValueError(
                f"unsupported source channel {index} for {buffer.channels}-channel audio"
            )
    if len(selected) > 2:
        raise ValueError(
            f"unsupported region channel count {len(selected)}: only mono/stereo supported"
        )
    return buffer.data[selected].copy()


def _trim_audio(
    data: np.ndarray, sample_rate: int, source_start: float, duration: float
) -> np.ndarray:
    frames = data.shape[1]
    start_sample = round(source_start * sample_rate)
    if start_sample < 0:
        raise ValueError("region source offset must not be negative")
    duration_samples = max(1, round(duration * sample_rate))
    if start_sample >= frames and duration_samples > 0:
        raise ValueError("region source offset exceeds source audio length")
    out = np.zeros((data.shape[0], duration_samples), dtype=np.float32)
    source_slice = data[:, start_sample : start_sample + duration_samples]
    if source_slice.shape[1] > 0:
        out[:, : source_slice.shape[1]] = source_slice
    return out


def read_region_audio(
    session_or_path: ArdourSession | str | Path, region_id: str | int
) -> AudioBuffer:
    """Load and trim the audio for one region (mono or stereo)."""
    session = _as_session(session_or_path)
    region, refs = _load_region(session, region_id)
    for path in region.source_paths:
        if not Path(path).is_file():
            raise FileNotFoundError(f"source audio file not found: {path}")
    loaded: dict[str, AudioBuffer] = {}
    for path in region.source_paths:
        loaded[path] = AudioBuffer.load(path)
    if len(region.source_paths) == 1:
        path = region.source_paths[0]
        buffer = loaded[path]
        data = _select_channels(buffer, refs, region.channels)
        sample_rate = buffer.sample_rate
    else:
        channel_arrays: list[np.ndarray] = []
        sample_rate = loaded[region.source_paths[0]].sample_rate
        for ref in refs:
            buffer = loaded[ref.path]
            if buffer.sample_rate != sample_rate:
                raise ValueError("unsupported multi-source region with differing sample rates")
            channel_index = 0 if ref.channel is None else ref.channel
            if channel_index < 0 or channel_index >= buffer.channels:
                raise ValueError(
                    f"unsupported source channel {channel_index} for {buffer.channels}-channel audio"
                )
            channel_arrays.append(buffer.data[channel_index : channel_index + 1])
        if len(channel_arrays) > 2:
            raise ValueError(
                f"unsupported region channel count {len(channel_arrays)}: "
                "only mono/stereo supported"
            )
        data = np.vstack(channel_arrays).astype(np.float32, copy=False)
    trimmed = _trim_audio(
        data,
        sample_rate,
        region.source_start_sec,
        region.duration_sec,
    )
    return AudioBuffer(trimmed, sample_rate)


def source_to_timeline_time(region: TimelineRegion, source_sec: float) -> float:
    """Convert a source-file second to its timeline second for ``region``."""
    return region.position_sec + float(source_sec) - region.source_start_sec


def timeline_to_source_time(region: TimelineRegion, timeline_sec: float) -> float:
    """Convert a timeline second to its source-file second for ``region``."""
    return float(timeline_sec) - region.position_sec + region.source_start_sec


def region_for_time(regions: Sequence[TimelineRegion], time_sec: float) -> TimelineRegion | None:
    """Return the first region whose timeline span contains ``time_sec``."""
    for region in regions:
        end = region.position_sec + region.duration_sec
        if region.position_sec <= time_sec < end:
            return region
    return None


def _session_range_end(session: ArdourSession) -> float | None:
    sps = session.superclocks_per_second
    bpm = session.bpm if session.bpm > 0 else 120.0
    for location in session.root.findall("Locations/Location"):
        flags = {flag.strip() for flag in (location.get("flags") or "").split(",")}
        if "IsSessionRange" not in flags:
            continue
        end_raw = location.get("end")
        if not end_raw:
            continue
        try:
            end_sc = parse_ardour_time(end_raw, bpm=bpm, superclocks_per_second=sps)
        except ValueError:
            continue
        return superclocks_to_seconds_at(end_sc, sps)
    return None


def render_track_analysis_buffer(
    session_or_path: ArdourSession | str | Path,
    track_name: str,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> AudioBuffer:
    """Render a track's unmuted audio regions onto a timeline buffer."""
    session = _as_session(session_or_path)
    regions = resolve_track_regions(session, track_name)
    active = [region for region in regions if not region.muted]
    if not active:
        raise ValueError(f"track {track_name!r} has no unmuted audio regions")
    max_region_end = max(region.position_sec + region.duration_sec for region in regions)
    session_end = _session_range_end(session)
    total_end = max(max_region_end, session_end or 0.0)
    crop_start = 0.0 if start_sec is None else float(start_sec)
    crop_end = total_end if end_sec is None else float(end_sec)
    if crop_start < 0:
        raise ValueError("start_sec must not be negative")
    if crop_end < crop_start:
        raise ValueError("end_sec must not precede start_sec")
    sample_rate = session.sample_rate
    window_start = round(crop_start * sample_rate)
    window_end = round(crop_end * sample_rate)
    total_frames = max(0, window_end - window_start)
    channels = min(2, max(region.channels for region in active))
    if channels <= 0:
        raise ValueError("unsupported channel count for track analysis")
    out = np.zeros((channels, total_frames), dtype=np.float32)
    for region in active:
        buffer = read_region_audio(session, region.id)
        if buffer.sample_rate != sample_rate:
            buffer = buffer.resample(sample_rate)
        data = buffer.data
        if data.shape[0] < channels:
            data = np.vstack([data, np.repeat(data[:1], channels - data.shape[0], axis=0)])
        elif data.shape[0] > channels:
            data = data[:channels]
        destination = round(region.position_sec * sample_rate)
        offset = destination - window_start
        source_start = max(0, -offset)
        dest_start = max(0, offset)
        length = min(data.shape[1] - source_start, total_frames - dest_start)
        if length > 0:
            out[:, dest_start : dest_start + length] += data[
                :, source_start : source_start + length
            ]
    return AudioBuffer(out, sample_rate)


__all__ = [
    "SourceRef",
    "TimelineRegion",
    "read_region_audio",
    "region_for_time",
    "render_track_analysis_buffer",
    "resolve_region_sources",
    "resolve_track_regions",
    "source_to_timeline_time",
    "timeline_to_source_time",
]
