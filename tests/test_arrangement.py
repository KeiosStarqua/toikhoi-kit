"""Tests for the arrangement model, YAML config and diffing."""

import pytest

from toikhoi_kit.arrangement import Section, Song, diff_arrangements, load_song, save_song
from toikhoi_kit.core import ArrangementIR, AutomationPoint


def _sample_song() -> Song:
    song = Song(name="demo", bpm=120.0, key="C minor", beats_per_bar=4)
    intro = song.add_section("intro", 4)
    intro.add("drums", "bass", "drums")
    verse = song.add_section("verse", 8)
    verse.add("drums", "bass", "keys")
    verse.automate("keys", "gain_db", -3.0, bar=4.5)
    chorus = song.add_section("chorus", 8)
    chorus.add("drums", "bass", "keys", "vocal")
    chorus.automate("vocal", "gain_db", -1.5, bar=0.0)
    return song


def test_section_add_and_automate_are_chainable():
    section = Section("intro", 4)
    assert section.add("drums", "bass", "drums") is section
    assert section.tracks == ["drums", "bass"]
    assert section.automate("bass", "gain_db", -6.0, bar=2.0) is section
    assert section.automation == [
        {"track": "bass", "parameter": "gain_db", "value": -6.0, "bar": 2.0}
    ]
    with pytest.raises(ValueError):
        Section("bad", 0)
    with pytest.raises(ValueError):
        Section("bad", -2)


def test_song_sections_tracks_and_ir():
    song = _sample_song()
    assert [s.name for s in song.sections] == ["intro", "verse", "chorus"]
    assert song.total_bars == 20
    assert song.tracks == ["drums", "bass", "keys", "vocal"]
    assert song.section("verse").bars == 8
    with pytest.raises(KeyError):
        song.section("outro")
    with pytest.raises(ValueError):
        song.add_section("intro", 4)

    ir = song.to_ir()
    assert isinstance(ir, ArrangementIR)
    assert ir.bpm == 120.0 and ir.key == "C minor" and ir.beats_per_bar == 4
    intro, verse, chorus = ir.sections
    assert intro["start_bar"] == 0 and intro["start_time"] == pytest.approx(0.0)
    assert intro["length_bars"] == 4 and intro["bars"] == 4
    assert verse["start_bar"] == 4 and verse["start_time"] == pytest.approx(8.0)
    assert chorus["start_bar"] == 12 and chorus["start_time"] == pytest.approx(24.0)
    assert {t["name"]: t["sections"] for t in ir.tracks} == {
        "drums": ["intro", "verse", "chorus"],
        "bass": ["intro", "verse", "chorus"],
        "keys": ["verse", "chorus"],
        "vocal": ["chorus"],
    }


def test_automation_for_computes_absolute_time():
    song = _sample_song()
    keys = song.automation_for("keys")
    assert keys == [{"time": pytest.approx((4 + 4.5) * 2.0), "parameter": "gain_db", "value": -3.0}]
    vocal = song.automation_for("vocal")
    assert vocal == [{"time": pytest.approx(24.0), "parameter": "gain_db", "value": -1.5}]
    assert song.automation_for("drums") == []
    # Changing tempo changes absolute times.
    song.bpm = 60.0
    assert song.automation_for("vocal")[0]["time"] == pytest.approx(48.0)
    assert AutomationPoint(time=1.0, value=-3.0).value == -3.0


def test_yaml_dict_roundtrip_and_files(tmp_path):
    song = _sample_song()
    data = song.to_dict()
    assert Song.from_dict(data).to_dict() == data
    assert Song.from_yaml(song.to_yaml()).to_dict() == data
    assert Song.from_yaml("name: empty\nbpm: 90\nsections: []").sections == []

    path = save_song(song, tmp_path / "nested" / "song.yaml")
    loaded = load_song(path)
    assert loaded.to_dict() == data
    assert loaded.name == "demo" and loaded.bpm == 120.0


def test_from_dict_accepts_mapping_sections_and_ir_shape():
    raw = {
        "name": "mapped",
        "bpm": 100,
        "key": "D",
        "sections": {
            "intro": {"bars": 4, "tracks": ["drums"]},
            "verse": {
                "bars": 8,
                "tracks": ["drums", "bass"],
                "automation": [{"track": "bass", "parameter": "gain_db", "value": -2, "bar": 1}],
            },
        },
    }
    song = Song.from_dict(raw)
    assert [s.name for s in song.sections] == ["intro", "verse"]
    assert song.section("verse").tracks == ["drums", "bass"]
    assert song.section("verse").automation[0]["value"] == -2

    ir_dict = _sample_song().to_ir().model_dump()
    assert Song.from_dict(ir_dict).to_dict() == _sample_song().to_dict()

    with pytest.raises(ValueError):
        Song.from_dict({"bpm": 120, "sections": [{"name": "no_bars"}]})
    with pytest.raises(ValueError):
        Song.from_dict({"bpm": 120, "sections": 5})
    with pytest.raises(ValueError):
        Song.from_dict({"bpm": 0, "sections": []})
    with pytest.raises(ValueError):
        Song.from_dict(
            {"bpm": 120, "sections": [{"name": "a", "bars": 4}, {"name": "a", "bars": 4}]}
        )


def test_song_validation_rules():
    with pytest.raises(ValueError):
        Song(bpm=0)
    with pytest.raises(ValueError):
        Song(beats_per_bar=0)

    empty = Song()
    assert any("no sections" in issue for issue in empty.validate())
    with pytest.raises(ValueError):
        empty.validate_or_raise()

    song = Song("ok")
    section = song.add_section("verse", 8)
    section.add("drums").automate("drums", "gain_db", -1.0, bar=8.0)
    assert song.validate() == []
    assert song.validate_or_raise() is None

    section.automate("ghost", "gain_db", -1.0, bar=0.0)
    issues = song.validate()
    assert any("unknown track" in issue and "ghost" in issue for issue in issues)

    song2 = Song("warn")
    a = song2.add_section("a", 4)
    a.add("drums", "bass")
    b = song2.add_section("b", 4)
    b.add("drums")
    b.automate("bass", "gain_db", -1.0, bar=1.0)
    b.automate("drums", "gain_db", -1.0, bar=9.0)
    issues = song2.validate()
    assert any("warning" in issue and "bass" in issue for issue in issues)
    assert any("out of range" in issue for issue in issues)


def test_diff_arrangements_reports_changes_accepting_ir_and_dicts():
    old = _sample_song()
    assert diff_arrangements(old, old.to_dict()) == []
    assert diff_arrangements(old, old.to_ir()) == []

    new = Song(name="demo", bpm=134.0, key="D minor", beats_per_bar=4)
    intro = new.add_section("intro", 4)
    intro.add("drums", "bass")
    chorus = new.add_section("chorus_2", 4)
    chorus.add("drums", "keys", "guitar")
    chorus.automate("keys", "gain_db", -6.0, bar=0.0)

    changes = diff_arrangements(old, new)
    assert "bpm: 120 -> 134" in changes
    assert "key: C minor -> D minor" in changes
    assert any("'verse' removed" in c for c in changes)
    assert any("'chorus' removed" in c for c in changes)
    assert any("'chorus_2' added" in c for c in changes)
    assert any("'intro'" in c and "bars" not in c for c in changes) is False
    changed_dict = old.to_dict()
    changed_dict["bpm"] = 134
    changed_dict["key"] = "D minor"
    changed_dict["sections"][2]["bars"] = 4
    changes2 = diff_arrangements(old, changed_dict)
    assert "bpm: 120 -> 134" in changes2
    assert "section 'chorus': bars 8 -> 4" in changes2

    renamed = old.to_dict()
    renamed["bpm"] = 120
    renamed["sections"][2]["name"] = "chorus_2"
    renamed["sections"][2]["bars"] = 16
    renamed["sections"][2]["tracks"] = ["drums"]
    renamed["sections"][2]["automation"] = []
    base = Song.from_dict(renamed)
    shrunk = Song.from_dict(renamed)
    shrunk.section("chorus_2").bars = 8
    assert "section 'chorus_2': bars 16 -> 8" in diff_arrangements(base, shrunk)

    modified = Song("demo", bpm=120.0, key="C minor")
    intro_m = modified.add_section("intro", 4)
    intro_m.add("drums", "bass")
    verse_m = modified.add_section("verse", 8)
    verse_m.add("drums", "bass", "keys", "synth")
    verse_m.automate("keys", "gain_db", -6.0, bar=4.5)
    verse_m.automate("bass", "gain_db", 0.0, bar=0.0)
    chorus_m = modified.add_section("chorus", 8)
    chorus_m.add("drums", "bass", "keys")
    chorus_m.automate("vocal", "gain_db", -1.5, bar=0.0)
    changes3 = diff_arrangements(old, modified)
    assert any("'verse'" in c and "tracks added ['synth']" in c for c in changes3)
    assert any("'chorus'" in c and "tracks removed ['vocal']" in c for c in changes3)
    assert any("automation" in c and "keys.gain_db" in c and "-3 -> -6" in c for c in changes3)
    assert any("automation added" in c and "bass.gain_db" in c for c in changes3)
    # Original sections' automation removal
    old_auto = Song("x", bpm=120.0)
    s = old_auto.add_section("a", 4)
    s.add("drums").automate("drums", "gain_db", -2.0, bar=1.0)
    new_auto = Song("x", bpm=120.0)
    new_auto.add_section("a", 4).add("drums")
    assert any("automation removed" in c for c in diff_arrangements(old_auto, new_auto))

    with pytest.raises(TypeError):
        diff_arrangements(old, 42)  # type: ignore[arg-type]
