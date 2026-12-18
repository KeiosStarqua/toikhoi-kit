"""Ardour audio source resolution and timeline rendering tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.daw.ardour.audio_sources import (
    TimelineRegion,
    read_region_audio,
    region_for_time,
    render_track_analysis_buffer,
    resolve_region_sources,
    resolve_track_regions,
    source_to_timeline_time,
    timeline_to_source_time,
)
from toikhoi_kit.daw.ardour.session import ArdourSession

SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" sample-rate="48000" name="demo" uuid="test-uuid">
  <Sources>
    <Source name="drums.wav" type="audio" id="101" channel="0" gain="1"/>
    <Source name="drums.wav" type="audio" id="102" channel="1" gain="1"/>
    <Source name="bass.wav" type="audio" id="103" channel="0" gain="1"/>
    <Source name="left.wav" type="audio" id="104" channel="0" gain="1"/>
    <Source name="right.wav" type="audio" id="105" channel="0" gain="1"/>
    <Source name="melody.mid" type="midi" id="106" channel="0" gain="1"/>
  </Sources>
  <Locations>
    <Location id="1400" name="session" start="a0" end="a564480000" flags="IsSessionRange" locked="0"/>
  </Locations>
  <Routes>
    <Route id="20" name="Drums" default-type="audio" active="1">
      <PresentationInfo order="1" flags="AudioTrack"/>
      <Controllable name="mute" id="21" value="0"/>
    </Route>
    <Route id="50" name="Bass" default-type="audio" active="1">
      <PresentationInfo order="2" flags="AudioTrack"/>
      <Controllable name="mute" id="51" value="0"/>
    </Route>
    <Route id="60" name="Keys" default-type="midi" active="1">
      <PresentationInfo order="3" flags="MidiTrack"/>
      <Controllable name="mute" id="61" value="0"/>
    </Route>
    <Route id="70" name="Split" default-type="audio" active="1">
      <PresentationInfo order="4" flags="AudioTrack"/>
      <Controllable name="mute" id="71" value="0"/>
    </Route>
    <Route id="80" name="Wide" default-type="audio" active="1">
      <PresentationInfo order="5" flags="AudioTrack"/>
      <Controllable name="mute" id="81" value="0"/>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="200" name="Drums.1" type="audio" orig-track-id="20">
      <Region name="loop_a" muted="0" start="a0" length="a282240000@a141120000" scale-amplitude="1" id="301" type="audio" source-0="101" source-1="102" master-source-0="101" master-source-1="102" channels="2"/>
      <Region name="loop_muted" muted="1" start="a0" length="a282240000@a423360000" scale-amplitude="1" id="302" type="audio" source-0="101" source-1="102" channels="2"/>
    </Playlist>
    <Playlist id="201" name="Bass.1" type="audio" orig-track-id="50">
      <Region name="bass_shifted" muted="0" locked="1" start="a141120000" length="a282240000@a282240000" scale-amplitude="1" id="303" type="audio" source-0="103" channels="1"/>
    </Playlist>
    <Playlist id="202" name="Keys.1" type="midi" orig-track-id="60">
      <Region name="midi_whole" muted="0" start="b0" length="b7680@a0" scale-amplitude="1" id="304" type="midi" channels="1"/>
    </Playlist>
    <Playlist id="203" name="Split.1" type="audio" orig-track-id="70">
      <Region name="split_stereo" muted="0" start="a0" length="a282240000@a0" scale-amplitude="1" id="305" type="audio" source-0="104" source-1="105" channels="2"/>
    </Playlist>
    <Playlist id="204" name="Wide.1" type="audio" orig-track-id="80">
      <Region name="wide_three" muted="0" start="a0" length="a282240000@a0" scale-amplitude="1" id="306" type="audio" source-0="104" channels="3"/>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="282240000">
    <Tempos>
      <Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Tempos>
    <Meters>
      <Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Meters>
  </TempoMap>
</Session>
"""


def _write_audio(path: Path, data: np.ndarray, sample_rate: int = 48000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    AudioBuffer(np.asarray(data, dtype=np.float32), sample_rate).save(path)


@pytest.fixture
def demo_session(tmp_path: Path) -> tuple[Path, ArdourSession, Path]:
    session_dir = tmp_path / "project"
    audio_dir = session_dir / "interchange" / "demo" / "audiofiles"
    audio_dir.mkdir(parents=True)
    (session_dir / "project.ardour").write_text(SESSION_XML, encoding="utf-8")

    sr = 48000
    frames = 2 * sr
    drums = np.empty((2, frames), dtype=np.float32)
    drums[0, :] = 0.25
    drums[1, :] = -0.25
    _write_audio(audio_dir / "drums.wav", drums, sr)

    bass_frames = 3 * sr
    bass = np.zeros(bass_frames, dtype=np.float32)
    bass[sr // 2 :] = 0.5
    _write_audio(audio_dir / "bass.wav", bass[np.newaxis, :], sr)

    left = np.full((1, sr), 0.2, dtype=np.float32)
    right = np.full((1, sr), 0.4, dtype=np.float32)
    _write_audio(audio_dir / "left.wav", left, sr)
    _write_audio(audio_dir / "right.wav", right, sr)
    return session_dir, ArdourSession(session_dir), audio_dir


def test_resolve_track_regions_and_region_sources(
    demo_session: tuple[Path, ArdourSession, Path],
) -> None:
    _, session, audio_dir = demo_session
    regions = resolve_track_regions(session, "Drums")
    assert [region.name for region in regions] == ["loop_a", "loop_muted"]
    first, second = regions
    assert isinstance(first, TimelineRegion)
    assert first.id == "301"
    assert first.source_paths == (str(audio_dir / "drums.wav"),)
    assert first.position_sec == pytest.approx(0.5)
    assert first.source_start_sec == pytest.approx(0.0)
    assert first.duration_sec == pytest.approx(1.0)
    assert first.sample_rate == 48000
    assert first.channels == 2
    assert first.muted is False
    assert first.locked is False
    assert first.length_stretch == pytest.approx(1.0)
    assert second.muted is True
    assert second.position_sec == pytest.approx(1.5)
    assert second.duration_sec == pytest.approx(1.0)

    bass = resolve_track_regions(session, "Bass")[0]
    assert bass.locked is True
    assert bass.channels == 1
    assert bass.position_sec == pytest.approx(1.0)
    assert bass.source_start_sec == pytest.approx(0.5)
    assert bass.source_paths == (str(audio_dir / "bass.wav"),)

    assert resolve_region_sources(session, 301) == (str(audio_dir / "drums.wav"),)
    assert resolve_region_sources(session, "303") == (str(audio_dir / "bass.wav"),)
    with pytest.raises(ValueError, match="no audio regions"):
        resolve_track_regions(session, "Keys")
    with pytest.raises(KeyError):
        resolve_region_sources(session, 999)


def test_source_offset_conversions(demo_session: tuple[Path, ArdourSession, Path]) -> None:
    _, session, _ = demo_session
    region = TimelineRegion(
        id="x",
        name="synthetic",
        source_paths=("synthetic.wav",),
        position_sec=20.0,
        source_start_sec=5.0,
        duration_sec=10.0,
        sample_rate=48000,
        channels=1,
        muted=False,
        locked=False,
    )
    assert source_to_timeline_time(region, 5.3) == pytest.approx(20.3)
    assert timeline_to_source_time(region, 20.3) == pytest.approx(5.3)
    assert source_to_timeline_time(region, 5.0) == pytest.approx(20.0)
    assert timeline_to_source_time(region, 20.0) == pytest.approx(5.0)

    bass = resolve_track_regions(session, "Bass")[0]
    assert source_to_timeline_time(bass, 0.75) == pytest.approx(1.25)
    assert timeline_to_source_time(bass, 1.25) == pytest.approx(0.75)


def test_read_region_audio_stereo_mono_and_trim(
    demo_session: tuple[Path, ArdourSession, Path],
) -> None:
    session_dir, session, _ = demo_session
    drums = read_region_audio(session, 301)
    assert drums.sample_rate == 48000
    assert drums.channels == 2
    assert drums.frames == 48000
    assert np.allclose(drums.data[0], 0.25, atol=1e-5)
    assert np.allclose(drums.data[1], -0.25, atol=1e-5)

    bass = read_region_audio(session_dir / "project.ardour", 303)
    assert bass.sample_rate == 48000
    assert bass.channels == 1
    assert bass.frames == 48000
    assert np.allclose(bass.data[0], 0.5, atol=1e-5)

    with pytest.raises(ValueError, match="not an audio region"):
        read_region_audio(session, 304)


def test_read_region_audio_split_channels_and_unsupported(
    demo_session: tuple[Path, ArdourSession, Path],
) -> None:
    _, session, _ = demo_session
    split = read_region_audio(session, 305)
    assert split.channels == 2
    assert split.frames == 48000
    assert np.allclose(split.data[0], 0.2, atol=1e-5)
    assert np.allclose(split.data[1], 0.4, atol=1e-5)

    with pytest.raises(ValueError, match="only mono/stereo supported"):
        read_region_audio(session, 306)


def test_render_track_analysis_buffer_placement_and_mute(
    demo_session: tuple[Path, ArdourSession, Path],
) -> None:
    _, session, _ = demo_session
    rendered = render_track_analysis_buffer(session, "Drums")
    assert rendered.sample_rate == 48000
    assert rendered.channels == 2
    assert rendered.frames == round(2.5 * 48000)
    assert rendered.data[0, 0] == pytest.approx(0.0)
    assert rendered.data[0, round(0.5 * 48000) - 1] == pytest.approx(0.0)
    start = round(0.5 * 48000)
    assert rendered.data[0, start] == pytest.approx(0.25, abs=1e-5)
    assert rendered.data[1, start] == pytest.approx(-0.25, abs=1e-5)
    assert rendered.data[0, round(1.0 * 48000)] == pytest.approx(0.25, abs=1e-5)
    # Region ends at 1.5 s and the following region is muted.
    assert rendered.data[0, round(1.5 * 48000)] == pytest.approx(0.0)
    assert rendered.data[0, round(2.0 * 48000)] == pytest.approx(0.0)

    window = render_track_analysis_buffer(session, "Drums", start_sec=1.0, end_sec=2.0)
    assert window.frames == 48000
    assert window.data[0, 0] == pytest.approx(0.25, abs=1e-5)
    assert window.data[1, 0] == pytest.approx(-0.25, abs=1e-5)
    assert window.data[0, round(0.5 * 48000) - 1] == pytest.approx(0.25, abs=1e-5)
    assert window.data[0, round(0.5 * 48000)] == pytest.approx(0.0)
    assert window.data[0, -1] == pytest.approx(0.0)

    bass = render_track_analysis_buffer(session, "Bass")
    assert bass.channels == 1
    assert bass.frames == round(2.0 * 48000)
    assert bass.data[0, 0] == pytest.approx(0.0)
    assert bass.data[0, round(1.0 * 48000) - 1] == pytest.approx(0.0)
    assert bass.data[0, round(1.0 * 48000)] == pytest.approx(0.5, abs=1e-5)
    assert bass.data[0, -1] == pytest.approx(0.5, abs=1e-5)

    with pytest.raises(ValueError, match="no audio regions"):
        render_track_analysis_buffer(session, "Keys")
    with pytest.raises(ValueError, match="end_sec"):
        render_track_analysis_buffer(session, "Drums", start_sec=1.0, end_sec=0.5)


def test_region_for_time(demo_session: tuple[Path, ArdourSession, Path]) -> None:
    _, session, _ = demo_session
    regions = resolve_track_regions(session, "Drums")
    found = region_for_time(regions, 0.75)
    assert found is not None and found.name == "loop_a"
    muted_region = region_for_time(regions, 1.5)
    assert muted_region is not None and muted_region.name == "loop_muted"
    assert region_for_time(regions, 99.0) is None


def test_missing_audio_file_raises_on_read(
    demo_session: tuple[Path, ArdourSession, Path],
) -> None:
    _, session, audio_dir = demo_session
    (audio_dir / "bass.wav").unlink()
    assert len(resolve_track_regions(session, "Bass")) == 1
    with pytest.raises(FileNotFoundError, match="not found"):
        read_region_audio(session, 303)


@pytest.mark.parametrize(
    ("attrs", "match"),
    [
        ('stretch="2.0"', "unsupported region warp/stretch"),
        ('warp="1"', "unsupported region warp/stretch"),
        ('time-domain="beat"', "unsupported region time domain"),
    ],
)
def test_unsupported_warp_and_time_domain_rejected(tmp_path: Path, attrs: str, match: str) -> None:
    session_dir = tmp_path / "broken"
    session_dir.mkdir()
    xml = SESSION_XML.replace(
        'id="301" type="audio"',
        f'id="301" type="audio" {attrs}',
        1,
    )
    (session_dir / "broken.ardour").write_text(xml, encoding="utf-8")
    session = ArdourSession(session_dir)
    with pytest.raises(ValueError, match=match):
        resolve_track_regions(session, "Drums")
