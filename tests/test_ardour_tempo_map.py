"""Ardour tempo map, meter map and session grid tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from toikhoi_kit.core import SUPERCLOCK_PER_SECOND
from toikhoi_kit.daw.ardour.session import ArdourSession
from toikhoi_kit.daw.ardour.tempo_map import (
    GridPoint,
    MeterSegment,
    TempoMap,
    TempoSegment,
    beat_to_sample,
    beat_to_seconds,
    generate_session_grid,
    get_nearest_grid_point,
    read_meter_map,
    read_tempo_map,
    seconds_to_beat,
    seconds_to_superclock,
    superclock_to_samples,
    superclock_to_seconds,
    time_signature,
)


def _sclock(seconds: float) -> int:
    return round(seconds * SUPERCLOCK_PER_SECOND)


def _write_session(
    tmp_path: Path,
    *,
    tempo_xml: str = "",
    meter_xml: str = "",
    tempo_map_attrs: str = 'superclocks-per-second="282240000"',
    session_attrs: str = 'sample-rate="48000" name="demo"',
    name: str = "demo",
) -> ArdourSession:
    session_dir = tmp_path / name
    session_dir.mkdir(parents=True)
    body = ""
    if tempo_xml or meter_xml or tempo_map_attrs:
        body = (
            f"  <TempoMap {tempo_map_attrs}>\n"
            f"    <Tempos>\n{tempo_xml}    </Tempos>\n"
            f"    <Meters>\n{meter_xml}    </Meters>\n"
            "  </TempoMap>\n"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="7004" {session_attrs}>\n'
        f"{body}"
        "</Session>\n"
    )
    (session_dir / f"{name}.ardour").write_text(xml, encoding="utf-8")
    return ArdourSession(session_dir)


def _tempo_xml(bpm: float, sclock: int, quarters: str, bbt: str, **attrs: str) -> str:
    extra = "".join(f' {key}="{value}"' for key, value in attrs.items())
    return (
        f'      <Tempo npm="{bpm}" enpm="{bpm}" note-type="4" type="Constant" '
        f'sclock="{sclock}" quarters="{quarters}" bbt="{bbt}"{extra}/>\n'
    )


def _meter_xml(beats: int, note: int, sclock: int, quarters: str, bbt: str) -> str:
    return (
        f'      <Meter note-value="{note}" divisions-per-bar="{beats}" '
        f'sclock="{sclock}" quarters="{quarters}" bbt="{bbt}"/>\n'
    )


def test_constant_tempo_108(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(108, 0, "0:0", "1|1|0"),
        meter_xml=_meter_xml(4, 4, 0, "0:0", "1|1|0"),
    )
    tempo_map = read_tempo_map(session)
    assert isinstance(tempo_map, TempoMap)
    assert len(tempo_map.segments) == 1
    segment = tempo_map.segments[0]
    assert isinstance(segment, TempoSegment)
    assert segment.start_beat == 0.0
    assert segment.start_sec == 0.0
    assert segment.bpm == pytest.approx(108.0)
    assert segment.end_beat is None
    assert beat_to_seconds(tempo_map, 1.0) == pytest.approx(60.0 / 108.0)
    assert seconds_to_beat(tempo_map, 60.0 / 108.0) == pytest.approx(1.0)
    assert beat_to_sample(tempo_map, 1.0) == round(48000 * 60.0 / 108.0)
    assert beat_to_sample(tempo_map, 1.0, sample_rate=44100) == round(44100 * 60.0 / 108.0)


def test_multiple_tempo_segments_and_roundtrip(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=(
            _tempo_xml(120, _sclock(0), "0:0", "1|1|0")
            + _tempo_xml(60, _sclock(2.0), "4:0", "2|1|0")
        ),
        meter_xml=_meter_xml(4, 4, 0, "0:0", "1|1|0"),
    )
    tempo_map = read_tempo_map(session)
    assert [segment.bpm for segment in tempo_map.segments] == [120.0, 60.0]
    assert tempo_map.segments[0].end_beat == 4.0
    assert tempo_map.segments[1].start_beat == 4.0
    assert tempo_map.segments[1].start_sec == pytest.approx(2.0)
    assert beat_to_seconds(tempo_map, 4.0) == pytest.approx(2.0)
    assert beat_to_seconds(tempo_map, 6.0) == pytest.approx(4.0)
    assert seconds_to_beat(tempo_map, 3.0) == pytest.approx(5.0)
    for beat in (0.0, 1.5, 4.0, 5.25, 10.0):
        assert seconds_to_beat(tempo_map, beat_to_seconds(tempo_map, beat)) == pytest.approx(beat)
    assert tempo_map.bpm_at_beat(3.0) == pytest.approx(120.0)
    assert tempo_map.bpm_at_beat(4.0) == pytest.approx(60.0)


def test_missing_sclock_is_computed_from_previous_segment(tmp_path: Path) -> None:
    second = (
        '      <Tempo npm="90" enpm="90" note-type="4" type="Constant" '
        'quarters="2:0" bbt="1|3|0"/>\n'
    )
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(120, 0, "0:0", "1|1|0") + second,
    )
    tempo_map = read_tempo_map(session)
    assert tempo_map.segments[1].start_beat == 2.0
    assert tempo_map.segments[1].start_sec == pytest.approx(1.0)


@pytest.mark.parametrize("tempo_type", ["Ramped", "Log"])
def test_tempo_ramp_types_rejected(tmp_path: Path, tempo_type: str) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=(
            f'      <Tempo npm="120" enpm="120" note-type="4" type="{tempo_type}" '
            'sclock="0" quarters="0:0" bbt="1|1|0"/>\n'
        ),
    )
    with pytest.raises(ValueError, match="unsupported tempo ramp"):
        read_tempo_map(session)


def test_tempo_ramp_attributes_rejected(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(120, 0, "0:0", "1|1|0", omega="1.0"),
    )
    with pytest.raises(ValueError, match="unsupported tempo ramp"):
        read_tempo_map(session)


def test_invalid_tempo_missing_position_and_bpm(tmp_path: Path) -> None:
    missing = _write_session(
        tmp_path / "missing",
        tempo_xml=('      <Tempo npm="120" enpm="120" note-type="4" type="Constant"/>\n'),
    )
    with pytest.raises(ValueError, match="missing position"):
        read_tempo_map(missing)
    bad_bpm = _write_session(
        tmp_path / "bad",
        tempo_xml=_tempo_xml(-10, 0, "0:0", "1|1|0"),
    )
    with pytest.raises(ValueError, match="bpm"):
        read_tempo_map(bad_bpm)


def test_missing_tempo_map_falls_back_to_session_bpm(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml="",
        meter_xml="",
        tempo_map_attrs="",
        session_attrs='sample-rate="44100" name="demo"',
    )
    tempo_map = read_tempo_map(session)
    assert tempo_map.segments == (TempoSegment(0.0, 0.0, 120.0),)
    assert tempo_map.meters == (MeterSegment(0.0, 0.0, 4, 4),)
    assert tempo_map.sample_rate == 44100
    assert read_meter_map(session) == [MeterSegment(0.0, 0.0, 4, 4)]


def test_meter_map_time_signature_and_downbeats(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(120, 0, "0:0", "1|1|0"),
        meter_xml=(
            _meter_xml(4, 4, 0, "0:0", "1|1|0") + _meter_xml(3, 4, _sclock(2.0), "4:0", "2|1|0")
        ),
    )
    meters = read_meter_map(session)
    assert [(m.beats_per_bar, m.note_value) for m in meters] == [(4, 4), (3, 4)]
    assert [time_signature(m) for m in meters] == ["4/4", "3/4"]
    assert meters[1].start_sec == pytest.approx(2.0)
    tempo_map = read_tempo_map(session)
    assert tempo_map.time_signature_at_beat(0.0) == "4/4"
    assert tempo_map.time_signature_at_beat(4.0) == "3/4"

    grid = generate_session_grid(session, 0.0, 2.0, subdivision=4)
    assert [point.is_downbeat for point in grid] == [True, False, False, False, True]
    assert [(point.bar, point.beat) for point in grid] == [
        (1, 1.0),
        (1, 2.0),
        (1, 3.0),
        (1, 4.0),
        (2, 1.0),
    ]
    assert grid[0] == GridPoint(
        index=0,
        time_sec=0.0,
        sample=0,
        bar=1,
        beat=1.0,
        subdivision=4,
        strength=1.0,
        is_downbeat=True,
    )
    assert grid[1].strength == pytest.approx(0.75)


def test_six_eight_meter_grid_downbeats(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(120, 0, "0:0", "1|1|0"),
        meter_xml=_meter_xml(6, 8, 0, "0:0", "1|1|0"),
    )
    tempo_map = read_tempo_map(session)
    meter = tempo_map.meters[0]
    assert meter.time_signature == "6/8"
    assert meter.bar_length_beats == pytest.approx(3.0)
    grid = generate_session_grid(session, 0.0, 1.5, subdivision=8)
    assert len(grid) == 7
    assert [point.beat for point in grid] == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 1.0]
    assert [point.bar for point in grid] == [1, 1, 1, 1, 1, 1, 2]
    assert [point.is_downbeat for point in grid] == [
        True,
        False,
        False,
        False,
        False,
        False,
        True,
    ]


def test_grid_at_108_bpm_subdivision_16(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(108, 0, "0:0", "1|1|0"),
        meter_xml=_meter_xml(4, 4, 0, "0:0", "1|1|0"),
    )
    grid = generate_session_grid(session, 0.0, 0.5, subdivision=16)
    step = 60.0 / 108.0 / 4.0
    assert len(grid) == 4
    assert grid[0].time_sec == pytest.approx(0.0)
    assert grid[1].time_sec == pytest.approx(step)
    assert grid[1].sample == round(step * 48000)
    assert grid[1].time_sec == pytest.approx(0.1388888889, abs=1e-9)
    assert grid[1].sample == 6667
    assert grid[1].is_downbeat is False
    assert grid[1].strength == pytest.approx(0.5)
    assert grid[0].subdivision == 16
    assert grid[0].index == 0


def test_grid_multiple_tempo_segments(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=(
            _tempo_xml(120, _sclock(0), "0:0", "1|1|0")
            + _tempo_xml(60, _sclock(2.0), "4:0", "2|1|0")
        ),
        meter_xml=_meter_xml(4, 4, 0, "0:0", "1|1|0"),
    )
    grid = generate_session_grid(session, 0.0, 4.0, subdivision=4)
    assert [point.time_sec for point in grid] == pytest.approx([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0])
    assert [(point.bar, point.beat) for point in grid][4:] == [
        (2, 1.0),
        (2, 2.0),
        (2, 3.0),
    ]
    assert grid[4].is_downbeat is True


def test_grid_anchor_uses_tempo_origin_not_zero_seconds(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(120, _sclock(1.0), "0:0", "1|1|0"),
        meter_xml=_meter_xml(4, 4, _sclock(1.0), "0:0", "1|1|0"),
    )
    tempo_map = read_tempo_map(session)
    assert tempo_map.beat_to_seconds(0.0) == pytest.approx(1.0)
    grid = generate_session_grid(session, 0.0, 2.0, subdivision=4)
    assert [point.time_sec for point in grid] == pytest.approx([1.0, 1.5, 2.0])
    assert grid[0].index == 0


def test_nearest_grid_point_and_empty() -> None:
    assert get_nearest_grid_point([], 1.0) is None
    grid = [
        GridPoint(0, 0.0, 0, 1, 1.0, 16),
        GridPoint(1, 0.125, 6000, 1, 1.25, 16),
        GridPoint(2, 0.25, 12000, 1, 1.5, 16),
    ]
    nearest = get_nearest_grid_point(grid, 0.13)
    assert nearest is not None and nearest.index == 1
    tie = get_nearest_grid_point(grid, 0.0625)
    assert tie is not None and tie.index == 0
    assert get_nearest_grid_point(grid, 5.0).index == 2


def test_grid_invalid_arguments(tmp_path: Path) -> None:
    session = _write_session(
        tmp_path,
        tempo_xml=_tempo_xml(120, 0, "0:0", "1|1|0"),
        meter_xml=_meter_xml(4, 4, 0, "0:0", "1|1|0"),
    )
    with pytest.raises(ValueError, match="subdivision"):
        generate_session_grid(session, 0.0, 1.0, subdivision=12)
    with pytest.raises(ValueError, match="end_sec"):
        generate_session_grid(session, 2.0, 1.0)
    with pytest.raises(ValueError, match="finite"):
        generate_session_grid(session, 0.0, float("inf"))


def test_superclock_helpers() -> None:
    assert seconds_to_superclock(1.0) == SUPERCLOCK_PER_SECOND
    assert seconds_to_superclock(0.5, 1000) == 500
    assert superclock_to_seconds(SUPERCLOCK_PER_SECOND) == pytest.approx(1.0)
    assert superclock_to_seconds(500, 1000) == pytest.approx(0.5)
    assert superclock_to_samples(SUPERCLOCK_PER_SECOND, 48000) == 48000
    assert superclock_to_samples(500, 1000, 1000) == 500
    with pytest.raises(ValueError):
        superclock_to_seconds(1, 0)
    with pytest.raises(ValueError):
        superclock_to_samples(1, 0)
