"""Ardour session copy tests (new XML, shared audio/peaks, CLI)."""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.daw.ardour import ArdourSession, copy_session, open_command, open_session

SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" sample-rate="48000" name="{name}" uuid="old-uuid">
  <ProgramVersion created-with="Ardour 9.11" modified-with="Ardour 9.11"/>
  <Config>
    <Option name="audio-search-path" value="{audio}"/>
  </Config>
  <Sources>
    <Source name="drums.wav" type="audio" id="101" channel="0" gain="1"/>
    <Source name="drums.wav" type="audio" id="102" channel="1" gain="1"/>
    <Source name="bass.wav" type="audio" id="103" channel="0" gain="1"/>
    <Source name="melody.mid" type="midi" id="104" channel="0" gain="1"/>
  </Sources>
  <Locations>
    <Location id="1400" name="session" start="a0" end="a564480000" flags="IsSessionRange" locked="0" timestamp="0" cue="0"/>
    <Location id="1402" name="Intro" start="a0" end="a282240000" flags="IsRangeMarker" locked="0" timestamp="0" cue="0"/>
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
      <Controllable name="solo" id="22" value="0"/>
      <Processor id="30" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="31" value="1"/>
      </Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="200" name="Drums.1" type="audio" orig-track-id="20">
      <Region name="loop_a" muted="0" start="a0" length="a282240000@a0" scale-amplitude="1" id="301" type="audio" source-0="101" source-1="102" master-source-0="101" master-source-1="102" channels="2"/>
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


def make_session(tmp_path: Path, name: str = "demo") -> Path:
    src = tmp_path / name
    audio = src / "interchange" / name / "audiofiles"
    midi = src / "interchange" / name / "midifiles"
    audio.mkdir(parents=True)
    midi.mkdir(parents=True)
    (src / "peaks").mkdir()
    (audio / "drums.wav").write_bytes(b"RIFF-drums")
    (audio / "bass.wav").write_bytes(b"RIFF-bass")
    (midi / "melody.mid").write_bytes(b"MThd-melody")
    (src / "peaks" / "a.peak").write_bytes(b"peak")
    (src / "instant.xml").write_text(
        '<instant><LastUsedSnapshot name="demo"/></instant>\n', encoding="utf-8"
    )
    (src / "rus.xml").write_text("<rus/>\n", encoding="utf-8")
    (src / f"{name}.ardour").write_text(
        SESSION_XML.format(name=name, audio=str(audio)), encoding="utf-8"
    )
    return src


def test_copy_session_creates_new_xml_and_shares_audio(tmp_path: Path) -> None:
    src = make_session(tmp_path)
    dst = tmp_path / "v2"
    new_xml = copy_session(src, dst)

    assert new_xml == dst / "v2.ardour"
    assert new_xml.is_file()
    root = ET.parse(new_xml).getroot()
    assert root.get("name") == "v2"
    assert root.get("uuid") != "old-uuid"
    assert len(root.get("uuid", "")) == 36

    expected_audio_dir = dst.resolve() / "interchange" / "v2" / "audiofiles"
    option = root.find("Config/Option[@name='audio-search-path']")
    assert option is not None
    assert option.get("value") == str(expected_audio_dir)
    assert root.find(".//Route[@name='Drums']") is not None
    assert len(root.findall(".//Playlist/Region")) == 1

    # Audio and peaks are relative symlinks to the source; MIDI is a real copy.
    audio_link = dst / "interchange" / "v2" / "audiofiles"
    peaks_link = dst / "peaks"
    midi_dir = dst / "interchange" / "v2" / "midifiles"
    assert audio_link.is_symlink()
    assert audio_link.resolve() == (src / "interchange" / "demo" / "audiofiles").resolve()
    assert (audio_link / "drums.wav").read_bytes() == b"RIFF-drums"
    assert peaks_link.is_symlink()
    assert peaks_link.resolve() == (src / "peaks").resolve()
    assert not midi_dir.is_symlink()
    assert (midi_dir / "melody.mid").read_bytes() == b"MThd-melody"

    for sub in ("analysis", "dead", "externals", "plugins"):
        assert (dst / sub).is_dir()
        assert not any((dst / sub).iterdir())
    assert 'name="v2"' in (dst / "instant.xml").read_text(encoding="utf-8")
    assert 'name="demo"' in (src / "instant.xml").read_text(encoding="utf-8")
    assert (dst / "rus.xml").read_text(encoding="utf-8") == "<rus/>\n"

    copied = ArdourSession(dst)
    assert copied.name == "v2"
    assert [track.name for track in copied.tracks()] == ["Master", "Drums"]
    assert len(copied.regions()) == 1


def test_copy_session_name_override_keeps_dir_name(tmp_path: Path) -> None:
    src = make_session(tmp_path)
    dst = tmp_path / "v3"
    new_xml = copy_session(src, dst, name="loi-hua-ban-mai-v3")

    assert new_xml == dst / "loi-hua-ban-mai-v3.ardour"
    root = ET.parse(new_xml).getroot()
    assert root.get("name") == "loi-hua-ban-mai-v3"
    assert root.get("uuid") != "old-uuid"
    option = root.find("Config/Option[@name='audio-search-path']")
    assert option is not None
    assert option.get("value") == str(
        dst.resolve() / "interchange" / "loi-hua-ban-mai-v3" / "audiofiles"
    )
    audio_link = dst / "interchange" / "loi-hua-ban-mai-v3" / "audiofiles"
    assert audio_link.is_symlink()
    assert audio_link.resolve() == (src / "interchange" / "demo" / "audiofiles").resolve()
    assert (dst / "loi-hua-ban-mai-v3.ardour").is_file()
    assert not (dst / "v3.ardour").exists()
    assert 'name="loi-hua-ban-mai-v3"' in (dst / "instant.xml").read_text(encoding="utf-8")
    assert ArdourSession(dst).name == "loi-hua-ban-mai-v3"

    with pytest.raises(ValueError, match="must match"):
        copy_session(src, tmp_path / "v4", name="bad name")
    assert not (tmp_path / "v4").exists()


def test_copy_session_accepts_xml_file_and_refuses_existing_or_bad_dst(tmp_path: Path) -> None:
    src = make_session(tmp_path)
    new_xml = copy_session(src / "demo.ardour", tmp_path / "v3")
    assert new_xml == tmp_path / "v3" / "v3.ardour"

    existing = tmp_path / "existing"
    existing.mkdir()
    sentinel = existing / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError, match="already exists"):
        copy_session(src, existing)
    assert sentinel.read_text(encoding="utf-8") == "keep"

    with pytest.raises(ValueError, match="session directory"):
        copy_session(src, tmp_path / "v4.ardour")
    with pytest.raises(ValueError, match="must match"):
        copy_session(src, tmp_path / "bad name")


def test_copy_session_finds_differently_named_xml_and_skips_empty_sources(
    tmp_path: Path,
) -> None:
    src = make_session(tmp_path)
    (src / "demo.ardour").rename(src / "song title.ardour")
    xml_path = src / "song title.ardour"
    xml_path.write_text(
        xml_path.read_text(encoding="utf-8").replace(
            "</Sources>",
            '  <Source name="sketch.mid" type="midi" flags="Writable,Empty" id="105"/>\n  </Sources>',
        ),
        encoding="utf-8",
    )
    dst = tmp_path / "v1"
    new_xml = copy_session(src, dst)
    assert new_xml == dst / "v1.ardour"
    assert (dst / "interchange" / "v1" / "midifiles" / "melody.mid").is_file()


def test_copy_session_failure_cleans_up_destination(tmp_path: Path) -> None:
    src = make_session(tmp_path)
    (src / "interchange" / "demo" / "audiofiles" / "bass.wav").unlink()
    dst = tmp_path / "broken"
    with pytest.raises(RuntimeError, match="unresolved sources"):
        copy_session(src, dst)
    assert not dst.exists()


def test_cli_ardour_copy_and_json(tmp_path: Path, monkeypatch) -> None:
    runner = CliRunner()
    src = make_session(tmp_path)
    dst = tmp_path / "v5"
    result = runner.invoke(app, ["daw", "ardour", "copy", str(src), str(dst), "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["name"] == "v5"
    assert data["source"] == str(src.resolve())
    assert data["destination"] == str(dst.resolve())
    assert data["session_file"] == str(dst / "v5.ardour")
    assert data["summary"]["track_count"] == 2
    assert data["summary"]["region_count"] == 1
    assert (dst / "v5.ardour").is_file()

    result = runner.invoke(app, ["daw", "ardour", "copy", str(src), str(dst)])
    assert result.exit_code == 1
    assert "already exists" in result.output

    text_dst = tmp_path / "v6"
    result = runner.invoke(app, ["daw", "ardour", "copy", str(src), str(text_dst)])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["name"] == "v6"
    monkeypatch.setattr("toikhoi_kit.cli.output._stdout_is_tty", lambda: True)
    text_dst2 = tmp_path / "v7"
    result = runner.invoke(app, ["daw", "ardour", "copy", str(src), str(text_dst2)])
    assert result.exit_code == 0, result.output
    assert "Created" in result.stdout and "shared with" in result.stdout

    named_dst = tmp_path / "v8"
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "copy",
            str(src),
            str(named_dst),
            "--name",
            "loi-hua-ban-mai-v8",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["name"] == "loi-hua-ban-mai-v8"
    assert (named_dst / "loi-hua-ban-mai-v8.ardour").is_file()


def test_open_session_resolves_differently_named_xml_and_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = make_session(tmp_path, "v1")
    xml_path = src / "song title.ardour"
    (src / "v1.ardour").rename(xml_path)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ardour9")

    expected = ["/usr/bin/ardour9", str(xml_path.resolve())]
    assert open_command(src) == expected
    assert open_command(xml_path) == expected
    assert open_session(src, dry_run=True) == expected

    launched: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        launched.append(command)
        return object()

    monkeypatch.setattr("toikhoi_kit.daw.ardour.open.subprocess.Popen", fake_popen)
    assert open_session(src) == xml_path.resolve()
    assert launched == [expected]

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="ardour9"):
        open_command(src)


def test_cli_ardour_open_dry_run_and_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    src = make_session(tmp_path, "v1")
    xml_path = src / "song title.ardour"
    (src / "v1.ardour").rename(xml_path)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ardour9")
    expected = ["/usr/bin/ardour9", str(xml_path.resolve())]

    result = runner.invoke(app, ["daw", "ardour", "open", str(src), "--dry-run", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["dry_run"] is True
    assert payload["data"]["session_file"] == str(xml_path.resolve())
    assert payload["data"]["command"] == " ".join(expected)

    result = runner.invoke(
        app, ["daw", "ardour", "session", "open", str(xml_path), "--dry-run", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["command"] == " ".join(expected)

    launched: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        launched.append(command)
        return object()

    monkeypatch.setattr("toikhoi_kit.daw.ardour.open.subprocess.Popen", fake_popen)
    result = runner.invoke(app, ["daw", "ardour", "open", str(src), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["session_file"] == str(xml_path.resolve())
    assert launched == [expected]
    registry = json.loads(
        (tmp_path / "config" / "toikhoi-kit" / "ardour-projects.json").read_text(encoding="utf-8")
    )
    assert registry["projects"] == [{"name": "v1", "session_file": str(xml_path.resolve())}]

    monkeypatch.setattr(shutil, "which", lambda name: None)
    result = runner.invoke(app, ["daw", "ardour", "open", str(src), "--dry-run", "--json"])
    assert result.exit_code == 6
    assert "ardour9" in result.output


def test_cli_ardour_register_and_open_by_name_from_any_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    src = make_session(tmp_path, "v1")
    xml_path = src / "v1.ardour"
    xml_path.write_text(
        xml_path.read_text(encoding="utf-8").replace('name="v1"', 'name="kham-pha-v1"'),
        encoding="utf-8",
    )
    renamed = src / "kham-pha-v1.ardour"
    xml_path.rename(renamed)

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    result = runner.invoke(app, ["daw", "ardour", "register", str(src), "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    assert data["name"] == "kham-pha-v1"
    assert data["session_file"] == str(renamed.resolve())

    result = runner.invoke(app, ["daw", "ardour", "project", "list", "--json"])
    assert result.exit_code == 0, result.output
    projects = json.loads(result.stdout)["data"]
    assert projects == [
        {
            "name": "kham-pha-v1",
            "session_file": str(renamed.resolve()),
            "session_dir": str(src.resolve()),
            "exists": True,
        }
    ]

    result = runner.invoke(app, ["daw", "ardour", "session", "inspect", "kham-pha-v1", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["name"] == "kham-pha-v1"

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ardour9")
    expected = ["/usr/bin/ardour9", str(renamed.resolve())]
    result = runner.invoke(app, ["daw", "ardour", "open", "kham-pha-v1", "--dry-run", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["command"] == " ".join(expected)

    launched: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        launched.append(command)
        return object()

    monkeypatch.setattr("toikhoi_kit.daw.ardour.open.subprocess.Popen", fake_popen)
    result = runner.invoke(app, ["daw", "ardour", "open", "kham-pha-v1", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["project"] == "kham-pha-v1"
    assert launched == [expected]
