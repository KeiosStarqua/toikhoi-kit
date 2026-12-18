"""Ardour XML parsing, automation helpers and render command tests."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AutomationPoint
from toikhoi_kit.daw.ardour import (
    ArdourSession,
    MarkerInfo,
    PluginInfo,
    RegionInfo,
    RenderError,
    TrackInfo,
    add_plugin_path,
    ardour_config_path,
    automation_events_text,
    automation_to_superclocks,
    automation_xml_dict,
    parse_ardour_time,
    parse_automation_events,
    region_at_time,
    render_session,
    timestamp_suffix,
    timestamped_path,
    track_automation,
)

SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" sample-rate="48000" name="demo" uuid="test-uuid">
  <ProgramVersion created-with="Ardour 9.11" modified-with="Ardour 9.11"/>
  <Sources>
    <Source name="drums.wav" type="audio" id="101" channel="0" gain="1"/>
    <Source name="drums.wav" type="audio" id="102" channel="1" gain="1"/>
    <Source name="bass.wav" type="audio" id="103" channel="0" gain="1"/>
  </Sources>
  <Locations>
    <Location id="1400" name="session" start="a0" end="a564480000" flags="IsSessionRange" locked="0" timestamp="0" cue="0"/>
    <Location id="1401" name="mark1" start="a282240000" end="a282240000" flags="IsMark" locked="0" timestamp="0" cue="0"/>
    <Location id="1402" name="Intro" start="a0" end="a282240000" flags="IsRangeMarker" locked="0" timestamp="0" cue="0"/>
    <Location id="1403" name="Verse" start="a282240000" end="a564480000" flags="IsRangeMarker" locked="0" timestamp="0" cue="0"/>
  </Locations>
  <Routes>
    <Route id="1" name="Master" default-type="audio" active="1">
      <PresentationInfo order="0" flags="MasterOut,OrderSet" color="0"/>
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="2" value="0"/>
      <Controllable name="solo" id="3" value="0"/>
      <Processor id="10" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="11" value="1"/>
      </Processor>
    </Route>
    <Route id="20" name="Drums" default-type="audio" active="1">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet" color="0"/>
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="21" value="0"/>
      <Controllable name="solo" id="22" value="1"/>
      <Processor id="30" name="Amp" active="1" type="amp">
        <Automation>
          <AutomationList automation-id="gain" id="31" interpolation-style="Linear" time-domain="AudioTime" state="On">
            <events>a0 0.5
a282240000 1.0</events>
          </AutomationList>
        </Automation>
        <Controllable name="gaincontrol" id="32" value="0.5"/>
      </Processor>
      <Processor id="40" name="ACE EQ" active="1" type="lv2" unique-id="urn:ardour:a-eq" count="2"/>
      <Processor id="41" name="meter-Drums" active="1" type="meter"/>
    </Route>
    <Route id="50" name="Bass" default-type="audio" active="1">
      <PresentationInfo order="2" flags="AudioTrack,OrderSet" color="0"/>
      <MuteMaster muted="1"/>
      <Controllable name="mute" id="51" value="1"/>
      <Controllable name="solo" id="52" value="0"/>
      <Processor id="53" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="54" value="1"/>
      </Processor>
    </Route>
    <Route id="60" name="Keys" default-type="midi" active="1">
      <PresentationInfo order="3" flags="MidiTrack,OrderSet" color="0"/>
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="61" value="0"/>
      <Controllable name="solo" id="62" value="0"/>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="200" name="Drums.1" type="audio" orig-track-id="20">
      <Region name="loop_a" muted="0" start="a0" length="a282240000@a141120000" scale-amplitude="1" id="301" type="audio" source-0="101" source-1="102" master-source-0="101" master-source-1="102" channels="2"/>
      <Region name="loop_b" muted="1" start="a0" length="a564480000@a423360000" scale-amplitude="0.5" id="302" type="audio" source-0="101" source-1="102" channels="2"/>
    </Playlist>
    <Playlist id="201" name="Bass.1" type="audio" orig-track-id="50">
      <Region name="bass_whole" muted="0" start="a282240000" length="a564480000@a0" scale-amplitude="1" id="303" type="audio" source-0="103" channels="1"/>
    </Playlist>
    <Playlist id="202" name="Keys.1" type="midi" orig-track-id="60">
      <Region name="midi_whole" muted="0" start="b0" length="b7680@a0" scale-amplitude="1" id="304" type="midi" channels="1"/>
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


@pytest.fixture
def demo_session(tmp_path: Path) -> tuple[Path, Path]:
    session_dir = tmp_path / "demo"
    session_dir.mkdir()
    session_file = session_dir / "demo.ardour"
    session_file.write_text(SESSION_XML, encoding="utf-8")
    return session_dir, session_file


def test_session_discovery_and_missing(tmp_path: Path, demo_session: tuple[Path, Path]) -> None:
    session_dir, session_file = demo_session
    from_dir = ArdourSession(session_dir)
    from_file = ArdourSession(session_file)
    assert from_dir.file == session_file.resolve()
    assert from_file.file == session_file.resolve()
    assert from_dir.session_dir == session_dir.resolve()
    assert from_dir.name == "demo"
    assert from_dir.sample_rate == 48000
    assert from_dir.bpm == 120.0
    assert from_dir.beats_per_bar == 4

    with pytest.raises(FileNotFoundError, match="not found"):
        ArdourSession(tmp_path / "missing")
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(FileNotFoundError, match="No Ardour session file"):
        ArdourSession(empty_dir)


def test_tracks_regions_markers_plugins(demo_session: tuple[Path, Path]) -> None:
    session = ArdourSession(demo_session[0])
    tracks = session.tracks()
    assert [track.name for track in tracks] == ["Master", "Drums", "Bass", "Keys"]
    assert all(isinstance(track, TrackInfo) for track in tracks)
    by_name = {track.name: track for track in tracks}
    assert by_name["Master"].kind == "master"
    assert by_name["Drums"].kind == "audio"
    assert by_name["Keys"].kind == "midi"

    drums = by_name["Drums"]
    assert drums.id == 20
    assert drums.muted is False
    assert drums.solo is True
    assert drums.gain == 0.5
    assert drums.gain_db == pytest.approx(-6.0206, abs=1e-3)
    assert drums.playlist_id == 200
    assert drums.region_count == 2

    bass = by_name["Bass"]
    assert bass.muted is True
    assert bass.solo is False
    assert bass.gain == pytest.approx(1.0)
    assert bass.gain_db == pytest.approx(0.0)
    assert bass.region_count == 1
    assert session.track("Bass").name == "Bass"
    with pytest.raises(KeyError):
        session.track("Nope")

    regions = session.regions()
    assert len(regions) == 4
    assert all(isinstance(region, RegionInfo) for region in regions)
    drums_regions = session.regions("Drums")
    assert [region.name for region in drums_regions] == ["loop_a", "loop_b"]
    first = drums_regions[0]
    assert first.track == "Drums"
    assert first.kind == "audio"
    assert first.position_seconds == pytest.approx(0.5)
    assert first.position_samples == 24000
    assert first.length_seconds == pytest.approx(1.0)
    assert first.length_samples == 48000
    assert first.start_seconds == pytest.approx(0.0)
    assert first.source_ids == ("101", "102")
    assert first.muted is False
    second = drums_regions[1]
    assert second.muted is True
    assert second.gain == pytest.approx(0.5)
    assert second.position_seconds == pytest.approx(1.5)
    assert second.length_seconds == pytest.approx(2.0)

    bass_region = session.regions("Bass")[0]
    assert bass_region.start_seconds == pytest.approx(1.0)
    assert bass_region.start_samples == 48000
    assert bass_region.position_seconds == pytest.approx(0.0)
    assert bass_region.length_seconds == pytest.approx(2.0)

    midi_region = session.regions("Keys")[0]
    assert midi_region.kind == "midi"
    assert midi_region.position_seconds == pytest.approx(0.0)
    assert midi_region.length_seconds == pytest.approx(2.0)

    at_time = region_at_time(session, 0.75, track="Drums")
    assert at_time is not None and at_time.name == "loop_a"
    assert region_at_time(session, 1.0, track="Drums") is not None
    assert region_at_time(session, 5.0) is None

    locations = session.locations()
    assert len(locations) == 4
    assert all(isinstance(marker, MarkerInfo) for marker in locations)
    markers = session.markers()
    assert [marker.name for marker in markers] == ["mark1", "Intro", "Verse"]
    mark1 = markers[0]
    assert mark1.is_mark is True
    assert mark1.is_range_marker is False
    assert mark1.start_seconds == pytest.approx(1.0)
    assert mark1.start_samples == 48000
    assert markers[1].is_range_marker is True
    assert markers[1].end_seconds == pytest.approx(1.0)
    assert locations[0].is_session_range is True
    assert locations[0].end_seconds == pytest.approx(2.0)

    plugins = session.plugins()
    assert plugins == [
        PluginInfo(
            track="Drums",
            processor_id=40,
            name="ACE EQ",
            type="lv2",
            unique_id="urn:ardour:a-eq",
            active=True,
        )
    ]
    assert session.plugins("Drums") == plugins
    assert session.plugins("Bass") == []

    data = session.inspect()
    assert data["name"] == "demo"
    assert data["sample_rate"] == 48000
    assert data["bpm"] == 120.0
    assert data["beats_per_bar"] == 4
    assert [t["name"] for t in data["tracks"]] == ["Master", "Drums", "Bass", "Keys"]
    assert [m["name"] for m in data["markers"]] == ["mark1", "Intro", "Verse"]
    assert data["summary"] == {
        "track_count": 4,
        "region_count": 4,
        "marker_count": 3,
        "plugin_count": 1,
    }
    json.dumps(data)


def test_automation_parse_and_conversion(demo_session: tuple[Path, Path]) -> None:
    session = ArdourSession(demo_session[0])
    points = track_automation(session, "Drums", "gain")
    assert [(point.time, point.value) for point in points] == [(0.0, 0.5), (1.0, 1.0)]
    assert track_automation(session, "Drums", "mute") == []
    assert track_automation(session, "Bass", "gain") == []

    parsed = parse_automation_events("a0 0.25\na141120000 0.75", bpm=120)
    assert [(point.time, point.value) for point in parsed] == [(0.0, 0.25), (0.5, 0.75)]
    assert parse_ardour_time("b1920", bpm=120) == 141120000
    assert parse_ardour_time("a42") == 42

    source_points = [AutomationPoint(time=0.0, value=1.0), (1.5, 0.5)]
    superclocks = automation_to_superclocks(source_points)
    assert superclocks == [(0, 1.0), (423360000, 0.5)]
    text = automation_events_text(source_points)
    assert text == "a0 1.0\na423360000 0.5"
    xml_dict = automation_xml_dict(source_points, automation_id="gain")
    assert xml_dict["automation-id"] == "gain"
    assert xml_dict["interpolation-style"] == "Linear"
    assert xml_dict["time-domain"] == "AudioTime"
    assert xml_dict["events"] == superclocks
    assert xml_dict["events_text"] == text


def test_render_dry_run_validation_and_missing_binary(
    tmp_path: Path, demo_session: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    session_dir, _ = demo_session
    out = tmp_path / "renders" / "mix.wav"
    command = render_session(
        session_dir,
        out,
        bits=24,
        executable="/usr/bin/ardour9-export",
        dry_run=True,
    )
    assert command == [
        "/usr/bin/ardour9-export",
        "-b",
        "24",
        "-o",
        str(out),
        str(session_dir.resolve()),
        "demo",
    ]
    assert not out.parent.exists()

    bits16 = render_session(
        session_dir, out, bits=16, executable="/usr/bin/ardour9-export", dry_run=True
    )
    assert bits16[2] == "16"
    with pytest.raises(ValueError):
        render_session(session_dir, out, bits=20, executable="/u/x", dry_run=True)

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError):
        render_session(session_dir, out, dry_run=True)


def test_render_fake_executable_success_and_failure(
    tmp_path: Path, demo_session: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    session_dir, _ = demo_session
    args_file = tmp_path / "args.txt"
    monkeypatch.setenv("ARGS_FILE", str(args_file))
    ok_script = tmp_path / "fake-ardour-export"
    ok_script.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$ARGS_FILE"\nexit 0\n')
    ok_script.chmod(0o755)

    out = tmp_path / "renders" / "mix.wav"
    result = render_session(session_dir, out, bits=24, executable=ok_script)
    assert result == out
    assert out.parent.is_dir()
    assert args_file.read_text().splitlines() == [
        "-b",
        "24",
        "-o",
        str(out),
        str(session_dir.resolve()),
        "demo",
    ]

    fail_script = tmp_path / "failing-ardour-export"
    fail_script.write_text('#!/bin/sh\necho "boom: session failed" >&2\nexit 3\n')
    fail_script.chmod(0o755)
    with pytest.raises(RenderError) as excinfo:
        render_session(session_dir, out, executable=fail_script)
    assert excinfo.value.returncode == 3
    assert excinfo.value.command[0] == str(fail_script)
    assert "boom: session failed" in excinfo.value.stderr
    assert "boom: session failed" in str(excinfo.value)


def test_timestamp_postfix():
    from datetime import datetime

    moment = datetime(2026, 12, 18, 9, 30, 0)
    assert timestamp_suffix(moment) == "20261218-093000"
    assert timestamped_path("out/v6_final.wav", "20261218-093000") == Path(
        "out/v6_final_20261218-093000.wav"
    )


def test_render_mute_routes_restores_session(
    tmp_path: Path, demo_session: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    session_dir, session_file = demo_session
    original = session_file.read_text(encoding="utf-8")
    instant = session_dir / "instant.xml"
    instant.write_text("<instant/>", encoding="utf-8")
    snapshot = tmp_path / "muted.xml"
    fake = tmp_path / "fake-ardour-export"
    fake.write_text(
        "#!/bin/sh\n"
        'cp "$5/demo.ardour" "$SNAPSHOT"\n'
        "printf '<instant>export</instant>' > \"$5/instant.xml\"\n"
        "exit 0\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("SNAPSHOT", str(snapshot))
    out = tmp_path / "beat.wav"
    result = render_session(session_dir, out, executable=fake, mute_routes=("Drums",))
    assert result == out
    assert not out.exists()
    muted_xml = snapshot.read_text(encoding="utf-8")
    assert 'name="Drums"' in muted_xml
    assert 'muted="1"' in muted_xml
    assert session_file.read_text(encoding="utf-8") == original
    assert instant.read_text(encoding="utf-8") == "<instant/>"
    with pytest.raises(ValueError, match="unknown route"):
        render_session(session_dir, out, executable=fake, mute_routes=("NoSuchBus",))


def test_add_plugin_path_updates_ardour_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "ardour9"
    cfg_dir.mkdir()
    cfg = cfg_dir / "config"
    cfg.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Ardour>\n  <Config>\n"
        '    <Option name="plugin-path-vst" value="/usr/local/lib/vst"/>\n'
        '    <Option name="plugin-path-vst3" value="/usr/lib/vst3"/>\n'
        "  </Config>\n</Ardour>\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert ardour_config_path() == cfg
    folder = tmp_path / "plugins"
    folder.mkdir()

    result = add_plugin_path(folder)
    assert result.added is True
    assert result.option == "plugin-path-vst3"
    assert result.path == str(folder.resolve())
    assert result.paths == ("/usr/lib/vst3", str(folder.resolve()))
    text = cfg.read_text(encoding="utf-8")
    assert f'<Option name="plugin-path-vst3" value="/usr/lib/vst3:{folder.resolve()}"/>' in text
    assert '<Option name="plugin-path-vst" value="/usr/local/lib/vst"/>' in text

    again = add_plugin_path(folder)
    assert again.added is False
    assert cfg.read_text(encoding="utf-8") == text


def test_add_plugin_path_inserts_option_and_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "ardour9"
    cfg_dir.mkdir()
    cfg = cfg_dir / "config"
    cfg.write_text("<Ardour>\n  <Config>\n  </Config>\n</Ardour>\n", encoding="utf-8")
    folder = tmp_path / "plugins"
    folder.mkdir()

    result = add_plugin_path(folder, plugin_format="lxvst", config_path=cfg)
    assert result.added is True
    assert f'    <Option name="plugin-path-lxvst" value="{folder.resolve()}"/>\n' in (
        cfg.read_text(encoding="utf-8")
    )
    with pytest.raises(ValueError, match="unknown plugin format"):
        add_plugin_path(folder, plugin_format="clap", config_path=cfg)
    with pytest.raises(FileNotFoundError, match="plugin folder not found"):
        add_plugin_path(tmp_path / "missing", config_path=cfg)
    with pytest.raises(FileNotFoundError, match="Ardour config not found"):
        add_plugin_path(folder, config_path=tmp_path / "nope" / "config")


def test_cli_plugin_path_add(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_dir = tmp_path / "ardour9"
    cfg_dir.mkdir()
    cfg = cfg_dir / "config"
    cfg.write_text(
        "<Ardour>\n  <Config>\n"
        '    <Option name="plugin-path-vst3" value=""/>\n'
        "  </Config>\n</Ardour>\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    folder = tmp_path / "VST3"
    folder.mkdir()
    runner = CliRunner()
    result = runner.invoke(app, ["daw", "ardour", "plugin", "path", "add", str(folder), "--json"])
    assert result.exit_code == 0, result.stdout
    payload = json.loads(result.stdout)
    assert payload["data"]["added"] is True
    assert payload["data"]["paths"] == [str(folder.resolve())]
    assert f'value="{folder.resolve()}"' in cfg.read_text(encoding="utf-8")
    missing = runner.invoke(
        app, ["daw", "ardour", "plugin", "path", "add", str(tmp_path / "nope"), "--json"]
    )
    assert missing.exit_code == 3
