"""Ardour tempo map, meter map and session grid parsing."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from bisect import bisect_right
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from toikhoi_kit.core import SAMPLE_RATE, SUPERCLOCK_PER_SECOND
from toikhoi_kit.core.timebase import seconds_to_superclocks as _seconds_to_superclocks
from toikhoi_kit.core.timebase import superclocks_to_seconds as _superclocks_to_seconds

from ._xml import ARDOUR_TICKS_PER_BEAT, parse_ardour_time
from .session import ArdourSession

_SUPPORTED_SUBDIVISIONS = frozenset({4, 8, 16, 32})


@dataclass(frozen=True)
class TempoSegment:
    """A piecewise-constant tempo segment in beat and second time."""

    start_beat: float
    start_sec: float
    bpm: float
    end_beat: float | None = None

    def __post_init__(self) -> None:
        if self.bpm <= 0:
            raise ValueError("tempo bpm must be positive")
        if self.end_beat is not None and self.end_beat < self.start_beat:
            raise ValueError("tempo end_beat must not precede start_beat")


@dataclass(frozen=True)
class MeterSegment:
    """A time-signature segment starting at a beat and second position."""

    start_beat: float
    start_sec: float
    beats_per_bar: int
    note_value: int = 4

    def __post_init__(self) -> None:
        if self.beats_per_bar <= 0:
            raise ValueError("meter beats_per_bar must be positive")
        if self.note_value <= 0:
            raise ValueError("meter note_value must be positive")

    @property
    def time_signature(self) -> str:
        """Time signature string such as ``"4/4"`` or ``"6/8"``."""
        return f"{self.beats_per_bar}/{self.note_value}"

    @property
    def bar_length_beats(self) -> float:
        """Bar length in quarter-note beats."""
        return self.beats_per_bar * 4.0 / self.note_value


def time_signature(meter: MeterSegment) -> str:
    """Return a time-signature string for ``meter``."""
    return meter.time_signature


@dataclass(frozen=True)
class TempoMap:
    """Piecewise-constant Ardour tempo and meter map."""

    segments: tuple[TempoSegment, ...]
    meters: tuple[MeterSegment, ...] = ()
    superclocks_per_second: int = SUPERCLOCK_PER_SECOND
    sample_rate: int = SAMPLE_RATE

    def __post_init__(self) -> None:
        object.__setattr__(self, "segments", tuple(self.segments))
        object.__setattr__(self, "meters", tuple(self.meters))
        if not self.segments:
            raise ValueError("tempo map needs at least one tempo segment")
        if self.superclocks_per_second <= 0:
            raise ValueError("superclocks_per_second must be positive")
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        previous_beat: float | None = None
        for segment in self.segments:
            if previous_beat is not None and segment.start_beat < previous_beat:
                raise ValueError("tempo segments must be sorted by start_beat")
            previous_beat = segment.start_beat
        if not self.meters:
            object.__setattr__(
                self,
                "meters",
                (MeterSegment(self.segments[0].start_beat, self.segments[0].start_sec, 4, 4),),
            )
        previous_meter_beat: float | None = None
        for meter in self.meters:
            if previous_meter_beat is not None and meter.start_beat < previous_meter_beat:
                raise ValueError("meter segments must be sorted by start_beat")
            previous_meter_beat = meter.start_beat

    @cached_property
    def start_beats(self) -> tuple[float, ...]:
        """Segment start beats in ascending order."""
        return tuple(segment.start_beat for segment in self.segments)

    @cached_property
    def start_seconds(self) -> tuple[float, ...]:
        """Segment start seconds in ascending order."""
        return tuple(segment.start_sec for segment in self.segments)

    @cached_property
    def meter_start_beats(self) -> tuple[float, ...]:
        """Meter segment start beats in ascending order."""
        return tuple(meter.start_beat for meter in self.meters)

    def _segment_for_beat(self, beat: float) -> TempoSegment:
        index = bisect_right(self.start_beats, beat) - 1
        return self.segments[max(0, index)]

    def _segment_for_seconds(self, seconds: float) -> TempoSegment:
        index = bisect_right(self.start_seconds, seconds) - 1
        return self.segments[max(0, index)]

    def _meter_for_beat(self, beat: float) -> MeterSegment:
        index = bisect_right(self.meter_start_beats, beat) - 1
        return self.meters[max(0, index)]

    def beat_to_seconds(self, beat: float) -> float:
        """Convert a quarter-note beat position to seconds."""
        beat = float(beat)
        segment = self._segment_for_beat(beat)
        return segment.start_sec + (beat - segment.start_beat) * 60.0 / segment.bpm

    def seconds_to_beat(self, seconds: float) -> float:
        """Convert seconds to a quarter-note beat position."""
        seconds = float(seconds)
        segment = self._segment_for_seconds(seconds)
        return segment.start_beat + (seconds - segment.start_sec) * segment.bpm / 60.0

    def beat_to_sample(self, beat: float, sample_rate: int | None = None) -> int:
        """Convert a beat position to the nearest sample index."""
        rate = self.sample_rate if sample_rate is None else int(sample_rate)
        if rate <= 0:
            raise ValueError("sample_rate must be positive")
        return round(self.beat_to_seconds(beat) * rate)

    def seconds_to_sample(self, seconds: float, sample_rate: int | None = None) -> int:
        """Convert seconds to the nearest sample index."""
        rate = self.sample_rate if sample_rate is None else int(sample_rate)
        if rate <= 0:
            raise ValueError("sample_rate must be positive")
        return round(float(seconds) * rate)

    def bpm_at_beat(self, beat: float) -> float:
        """Return the tempo active at a beat position."""
        return self._segment_for_beat(float(beat)).bpm

    def bpm_at_seconds(self, seconds: float) -> float:
        """Return the tempo active at a time in seconds."""
        return self._segment_for_seconds(float(seconds)).bpm

    def meter_at_beat(self, beat: float) -> MeterSegment:
        """Return the meter active at a beat position."""
        return self._meter_for_beat(float(beat))

    def time_signature_at_beat(self, beat: float) -> str:
        """Return the time signature active at a beat position."""
        return self._meter_for_beat(float(beat)).time_signature

    def meter_at_seconds(self, seconds: float) -> MeterSegment:
        """Return the meter active at a time in seconds."""
        return self._meter_for_beat(self.seconds_to_beat(seconds))


@dataclass(frozen=True)
class GridPoint:
    """One point on the session beat/subdivision grid."""

    index: int
    time_sec: float
    sample: int
    bar: int
    beat: float
    subdivision: int
    strength: float = 1.0
    is_downbeat: bool = False


def superclock_to_seconds(
    superclocks: int, superclocks_per_second: int = SUPERCLOCK_PER_SECOND
) -> float:
    """Convert Ardour superclocks to seconds."""
    if superclocks_per_second <= 0:
        raise ValueError("superclocks_per_second must be positive")
    if superclocks_per_second == SUPERCLOCK_PER_SECOND:
        return float(_superclocks_to_seconds(superclocks))
    return superclocks / superclocks_per_second


def seconds_to_superclock(
    seconds: float, superclocks_per_second: int = SUPERCLOCK_PER_SECOND
) -> int:
    """Convert seconds to Ardour superclocks."""
    if superclocks_per_second <= 0:
        raise ValueError("superclocks_per_second must be positive")
    if superclocks_per_second == SUPERCLOCK_PER_SECOND:
        return _seconds_to_superclocks(seconds)
    return round(float(seconds) * superclocks_per_second)


def superclock_to_samples(
    superclocks: int,
    sample_rate: int = SAMPLE_RATE,
    superclocks_per_second: int = SUPERCLOCK_PER_SECOND,
) -> int:
    """Convert Ardour superclocks to the nearest sample index."""
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    return round(superclock_to_seconds(superclocks, superclocks_per_second) * sample_rate)


def beat_to_seconds(tempo_map: TempoMap, beat: float) -> float:
    """Convert a beat position to seconds using ``tempo_map``."""
    return tempo_map.beat_to_seconds(beat)


def seconds_to_beat(tempo_map: TempoMap, seconds: float) -> float:
    """Convert seconds to a beat position using ``tempo_map``."""
    return tempo_map.seconds_to_beat(seconds)


def beat_to_sample(tempo_map: TempoMap, beat: float, sample_rate: int | None = None) -> int:
    """Convert a beat position to a sample index using ``tempo_map``."""
    return tempo_map.beat_to_sample(beat, sample_rate)


def _as_session(session_or_path: ArdourSession | str | Path) -> ArdourSession:
    if isinstance(session_or_path, ArdourSession):
        return session_or_path
    return ArdourSession(session_or_path)


def _parse_superclock_value(
    value: str | None,
    *,
    bpm: float,
    superclocks_per_second: int,
) -> int | None:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    if text[0] in {"a", "b"}:
        return parse_ardour_time(
            text,
            bpm=bpm,
            superclocks_per_second=superclocks_per_second,
        )
    try:
        return int(float(text))
    except ValueError as exc:
        raise ValueError(f"invalid superclock value: {value!r}") from exc


def _parse_quarters(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    text = value.strip()
    if ":" not in text:
        try:
            return float(text)
        except ValueError as exc:
            raise ValueError(f"invalid quarters value: {value!r}") from exc
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"invalid quarters value: {value!r}")
    try:
        beats = float(parts[0])
        ticks = float(parts[1])
    except ValueError as exc:
        raise ValueError(f"invalid quarters value: {value!r}") from exc
    return beats + ticks / ARDOUR_TICKS_PER_BEAT


def _parse_bbt(
    value: str | None,
    *,
    beats_per_bar: int = 4,
    note_value: int = 4,
) -> float | None:
    if value is None or not value.strip():
        return None
    parts = value.strip().split("|")
    if len(parts) != 3:
        raise ValueError(f"invalid bbt value: {value!r}")
    try:
        bar = int(parts[0])
        beat = int(parts[1])
        tick = int(parts[2])
    except ValueError as exc:
        raise ValueError(f"invalid bbt value: {value!r}") from exc
    if bar < 1 or beat < 1 or tick < 0:
        raise ValueError(f"invalid bbt value: {value!r}")
    bar_quarters = beats_per_bar * 4.0 / note_value
    beat_quarters = 4.0 / note_value
    return (bar - 1) * bar_quarters + (beat - 1) * beat_quarters + tick / ARDOUR_TICKS_PER_BEAT


def _check_tempo_supported(tempo: ET.Element) -> None:
    tempo_type = (tempo.get("type") or "").strip().lower()
    if tempo_type and tempo_type not in {"constant", "constant-tempo", "fixed"}:
        raise ValueError(f"unsupported tempo ramp: type={tempo.get('type')!r}")
    ramp_attrs = {"omega", "mu", "nu", "ro"}
    for key in tempo.attrib:
        lower = key.strip().lower()
        if "ramp" in lower or lower in ramp_attrs:
            raise ValueError(f"unsupported tempo ramp: attribute={key!r}")
    for child in tempo:
        if child.tag.strip().lower() in {"ramp", "log", "warp"}:
            raise ValueError(f"unsupported tempo ramp: element=<{child.tag}>")


def _tempo_bpm(tempo: ET.Element) -> float:
    raw = tempo.get("enpm") or tempo.get("npm") or tempo.get("bpm") or tempo.get("value")
    if raw is None:
        raise ValueError("tempo entry is missing bpm/npm")
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"invalid tempo bpm: {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"tempo bpm must be positive: {raw!r}")
    note_raw = tempo.get("note-type") or tempo.get("note-value") or "4"
    try:
        note_type = int(note_raw)
    except ValueError as exc:
        raise ValueError(f"invalid tempo note-type: {note_raw!r}") from exc
    if note_type <= 0:
        raise ValueError(f"tempo note-type must be positive: {note_raw!r}")
    return value if note_type == 4 else value * 4.0 / note_type


def _parse_meters(tempo_map: ET.Element, session: ArdourSession) -> tuple[MeterSegment, ...]:
    sps = session.superclocks_per_second
    bpm = session.bpm if session.bpm > 0 else 120.0
    raw_meters: list[MeterSegment] = []
    for meter in tempo_map.findall("Meters/Meter"):
        note_raw = meter.get("note-value") or meter.get("note-type") or "4"
        beats_raw = (
            meter.get("divisions-per-bar")
            or meter.get("beats-per-bar")
            or meter.get("beats")
            or "4"
        )
        try:
            note_value = int(note_raw)
            beats_per_bar = int(beats_raw)
        except ValueError as exc:
            raise ValueError(f"invalid meter values: note={note_raw!r} bar={beats_raw!r}") from exc
        if note_value <= 0 or beats_per_bar <= 0:
            raise ValueError("meter note-value and divisions-per-bar must be positive")
        start_sec_sc = _parse_superclock_value(
            meter.get("sclock"), bpm=bpm, superclocks_per_second=sps
        )
        start_beat = _parse_quarters(meter.get("quarters"))
        if start_beat is None:
            start_beat = _parse_bbt(
                meter.get("bbt"),
                beats_per_bar=beats_per_bar,
                note_value=note_value,
            )
        raw_meters.append(
            MeterSegment(
                start_beat=0.0 if start_beat is None else start_beat,
                start_sec=(
                    0.0 if start_sec_sc is None else superclock_to_seconds(start_sec_sc, sps)
                ),
                beats_per_bar=beats_per_bar,
                note_value=note_value,
            )
        )
    if not raw_meters:
        return (
            MeterSegment(0.0, 0.0, session.beats_per_bar if session.beats_per_bar > 0 else 4, 4),
        )
    raw_meters.sort(key=lambda item: (item.start_beat, item.start_sec))
    return tuple(raw_meters)


def _parse_tempos(tempo_map: ET.Element, session: ArdourSession) -> tuple[TempoSegment, ...]:
    sps = session.superclocks_per_second
    bpm_fallback = session.bpm if session.bpm > 0 else 120.0
    entries: list[tuple[float | None, float | None, float]] = []
    for tempo in tempo_map.findall("Tempos/Tempo"):
        _check_tempo_supported(tempo)
        bpm = _tempo_bpm(tempo)
        start_sec_sc = _parse_superclock_value(
            tempo.get("sclock"), bpm=bpm_fallback, superclocks_per_second=sps
        )
        start_beat = _parse_quarters(tempo.get("quarters"))
        if start_beat is None:
            start_beat = _parse_bbt(tempo.get("bbt"))
        if start_beat is None and start_sec_sc is None:
            raise ValueError("tempo entry is missing position (sclock/quarters/bbt)")
        start_sec = None if start_sec_sc is None else superclock_to_seconds(start_sec_sc, sps)
        entries.append((start_beat, start_sec, bpm))
    if not entries:
        return (TempoSegment(0.0, 0.0, session.bpm if session.bpm > 0 else 120.0),)
    entries.sort(
        key=lambda item: (
            item[0] if item[0] is not None else math.inf,
            item[1] if item[1] is not None else math.inf,
        )
    )
    resolved: list[tuple[float, float, float]] = []
    for beat, seconds, bpm in entries:
        if not resolved:
            beat_v = 0.0 if beat is None else float(beat)
            sec_v = 0.0 if seconds is None else float(seconds)
        else:
            prev_beat, prev_sec, prev_bpm = resolved[-1]
            if beat is None and seconds is None:
                raise ValueError("tempo entry is missing position")
            if beat is None:
                assert seconds is not None
                beat_v = prev_beat + (float(seconds) - prev_sec) * prev_bpm / 60.0
            else:
                beat_v = float(beat)
            if seconds is None:
                sec_v = prev_sec + (beat_v - prev_beat) * 60.0 / prev_bpm
            else:
                sec_v = float(seconds)
            if beat_v < prev_beat or sec_v < prev_sec:
                raise ValueError("tempo segments must be ordered by position")
        resolved.append((beat_v, sec_v, bpm))
    segments: list[TempoSegment] = []
    for index, (beat_v, sec_v, bpm) in enumerate(resolved):
        end_beat = resolved[index + 1][0] if index + 1 < len(resolved) else None
        segments.append(
            TempoSegment(
                start_beat=beat_v,
                start_sec=sec_v,
                bpm=bpm,
                end_beat=end_beat,
            )
        )
    return tuple(segments)


def read_tempo_map(session_or_path: ArdourSession | str | Path) -> TempoMap:
    """Read the tempo and meter map from an Ardour session (or session path)."""
    session = _as_session(session_or_path)
    tempo_map_el = session.root.find("TempoMap")
    if tempo_map_el is None:
        bpm = session.bpm if session.bpm > 0 else 120.0
        beats_per_bar = session.beats_per_bar if session.beats_per_bar > 0 else 4
        return TempoMap(
            segments=(TempoSegment(0.0, 0.0, bpm),),
            meters=(MeterSegment(0.0, 0.0, beats_per_bar, 4),),
            superclocks_per_second=session.superclocks_per_second,
            sample_rate=session.sample_rate,
        )
    meters = _parse_meters(tempo_map_el, session)
    segments = _parse_tempos(tempo_map_el, session)
    return TempoMap(
        segments=segments,
        meters=meters,
        superclocks_per_second=session.superclocks_per_second,
        sample_rate=session.sample_rate,
    )


def read_meter_map(session_or_path: ArdourSession | str | Path) -> list[MeterSegment]:
    """Read the meter segments from an Ardour session (or session path)."""
    return list(read_tempo_map(session_or_path).meters)


def _snap(value: float, tolerance: float = 1e-6) -> float:
    nearest = round(value)
    return float(nearest) if abs(value - nearest) <= tolerance else value


def _bar_and_beat(tempo_map: TempoMap, beat: float) -> tuple[int, float, bool]:
    meter = tempo_map._meter_for_beat(beat)
    index = tempo_map.meters.index(meter)
    bars_before = 0
    for previous_index in range(index):
        start = tempo_map.meters[previous_index]
        end = tempo_map.meters[previous_index + 1].start_beat
        bar_length = start.bar_length_beats
        bars_before += round((end - start.start_beat) / bar_length)
    position = beat - meter.start_beat
    bar_length = meter.bar_length_beats
    if bar_length <= 0:
        raise ValueError("meter bar length must be positive")
    bar_offset = math.floor((position + 1e-9) / bar_length)
    position_in_bar = position - bar_offset * bar_length
    if abs(position_in_bar) <= 1e-6 or abs(position_in_bar - bar_length) <= 1e-6:
        position_in_bar = 0.0
        if abs(position - bar_offset * bar_length - bar_length) <= 1e-6:
            bar_offset += 1
    bar = bars_before + bar_offset + 1
    note_beat_quarters = 4.0 / meter.note_value
    beat_in_bar = _snap(position_in_bar / note_beat_quarters) + 1.0
    is_downbeat = abs(position_in_bar) <= 1e-6
    return bar, beat_in_bar, is_downbeat


def generate_session_grid(
    session_or_path: ArdourSession | str | Path,
    start_sec: float,
    end_sec: float,
    subdivision: int = 16,
) -> list[GridPoint]:
    """Generate session grid points in ``[start_sec, end_sec]``.

    ``subdivision`` is a note value (4, 8, 16 or 32). The grid is anchored at
    the first tempo segment's origin, which may not be at second zero.
    """
    if subdivision not in _SUPPORTED_SUBDIVISIONS:
        raise ValueError(f"unsupported grid subdivision: {subdivision!r}")
    start = float(start_sec)
    end = float(end_sec)
    if not math.isfinite(start) or not math.isfinite(end):
        raise ValueError("grid bounds must be finite")
    if end < start:
        raise ValueError("grid end_sec must not precede start_sec")
    session = _as_session(session_or_path)
    tempo_map = read_tempo_map(session)
    origin_segment = tempo_map.segments[0]
    origin_beat = origin_segment.start_beat
    step_beats = 4.0 / subdivision
    sample_rate = tempo_map.sample_rate
    if start <= origin_segment.start_sec:
        k = 0
    else:
        approx_beat = tempo_map.seconds_to_beat(start)
        k = max(0, math.floor((approx_beat - origin_beat) / step_beats) - 1)
    points: list[GridPoint] = []
    index = 0
    max_iterations = 10_000_000
    iterations = 0
    while iterations < max_iterations:
        iterations += 1
        beat = origin_beat + k * step_beats
        time_sec = tempo_map.beat_to_seconds(beat)
        if time_sec > end + 1e-9:
            break
        if time_sec >= start - 1e-9:
            bar, beat_in_bar, is_downbeat = _bar_and_beat(tempo_map, beat)
            if is_downbeat:
                strength = 1.0
            elif abs(beat_in_bar - round(beat_in_bar)) <= 1e-6:
                strength = 0.75
            else:
                strength = 0.5
            points.append(
                GridPoint(
                    index=index,
                    time_sec=time_sec,
                    sample=round(time_sec * sample_rate),
                    bar=bar,
                    beat=beat_in_bar,
                    subdivision=subdivision,
                    strength=strength,
                    is_downbeat=is_downbeat,
                )
            )
            index += 1
        k += 1
    return points


def get_nearest_grid_point(grid: list[GridPoint], time_sec: float) -> GridPoint | None:
    """Return the grid point nearest ``time_sec`` using binary search."""
    if not grid:
        return None
    target = float(time_sec)
    low = 0
    high = len(grid) - 1
    while low < high:
        middle = (low + high) // 2
        if grid[middle].time_sec < target:
            low = middle + 1
        else:
            high = middle
    best = grid[low]
    if low > 0:
        previous = grid[low - 1]
        if abs(previous.time_sec - target) <= abs(best.time_sec - target):
            best = previous
    return best


__all__ = [
    "GridPoint",
    "MeterSegment",
    "TempoMap",
    "TempoSegment",
    "beat_to_sample",
    "beat_to_seconds",
    "generate_session_grid",
    "get_nearest_grid_point",
    "read_meter_map",
    "read_tempo_map",
    "seconds_to_beat",
    "seconds_to_superclock",
    "superclock_to_samples",
    "superclock_to_seconds",
    "time_signature",
]
