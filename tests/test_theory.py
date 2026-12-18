"""Tests for the theory module (chords, key-aware progressions, melody, bass, voicings)."""

import pytest

from toikhoi_kit.midi import Note, write_midi
from toikhoi_kit.theory import (
    COMMON_PROGRESSIONS,
    HarmonyEngine,
    analyze_melody,
    detect_dissonance,
    generate_bassline,
    generate_voicings,
    parse_chord,
    suggest_chords,
    to_key,
    transpose_progression,
    validate_progression,
)


def test_parse_chord_qualities_and_spelling():
    c = parse_chord("C")
    assert (c.root_pc, c.root_name, c.quality, c.symbol) == (0, "C", "maj", "C")
    assert c.intervals == (0, 4, 7)
    assert c.note_names == ["C", "E", "G"]

    expected = {
        "Cm": (0, 3, 7),
        "Cmaj7": (0, 4, 7, 11),
        "Cm7": (0, 3, 7, 10),
        "C7": (0, 4, 7, 10),
        "Cm7b5": (0, 3, 6, 10),
        "Cdim": (0, 3, 6),
        "Cdim7": (0, 3, 6, 9),
        "Caug": (0, 4, 8),
        "Csus2": (0, 2, 7),
        "Csus4": (0, 5, 7),
        "C6": (0, 4, 7, 9),
        "Cm6": (0, 3, 7, 9),
        "Cadd9": (0, 4, 7, 14),
    }
    for symbol, intervals in expected.items():
        assert parse_chord(symbol).intervals == intervals

    assert parse_chord("Bbm7").note_names == ["Bb", "Db", "F", "Ab"]
    assert parse_chord("Dbmaj7").note_names == ["Db", "F", "Ab", "C"]
    assert parse_chord("Gbmaj7").note_names == ["Gb", "Bb", "Db", "F"]
    assert parse_chord("Ab").note_names == ["Ab", "C", "Eb"]
    assert parse_chord("F#m7b5").note_names == ["F#", "A", "C", "E"]
    assert parse_chord("Bmin7").symbol == "Bm7"


def test_parse_chord_rejects_garbage():
    for bad in ("", "H7", "Cblah", "Qmaj7", "C##", "  "):
        with pytest.raises(ValueError):
            parse_chord(bad)


def test_validate_progressions_in_major_keys():
    engine = HarmonyEngine("Db major", bpm=96, beats_per_bar=3)
    report = engine.validate_progression(["Dbmaj7", "Ab", "Bbm7", "Gbmaj7"])
    assert report.ok is True
    assert report.key == "Db major"
    assert report.issues == []
    assert [item.degree_label for item in report.items] == ["I", "V", "vi", "IV"]
    assert all(item.diatonic for item in report.items)
    assert report.items[0].notes == ["Db", "F", "Ab", "C"]
    assert report.items[2].notes == ["Bb", "Db", "F", "Ab"]

    c_report = validate_progression(["C", "G", "Am", "F"], key="C major")
    assert c_report.ok is True
    assert [item.degree_label for item in c_report.items] == ["I", "V", "vi", "IV"]
    assert all(item.diatonic for item in c_report.items)


def test_validate_progression_borrowed_and_garbage():
    engine = HarmonyEngine("C major")
    borrowed = engine.validate_progression(["C", "Fm", "G"])
    assert borrowed.ok is True
    assert borrowed.items[1].diatonic is False
    assert borrowed.items[1].issues and borrowed.issues

    broken = engine.validate_progression(["C", "H7", "G"])
    assert broken.ok is False
    assert len(broken.items) == 2
    assert any("H7" in issue for issue in broken.issues)


def test_suggest_chords_bars_and_key_spelling():
    engine = HarmonyEngine("Db major")
    assert engine.suggest_chords(4) == ["Db", "Ab", "Bbm", "Gb"]
    assert engine.suggest_chords(8) == ["Db", "Ab", "Bbm", "Gb"] * 2
    assert engine.suggest_chords(2) == ["Db", "Ab"]
    assert engine.suggest_chords(4, progression=["I", "vi", "ii", "V"]) == [
        "Db",
        "Bbm",
        "Ebm",
        "Ab",
    ]
    assert engine.suggest_chords(3, progression="ii-V-I-I") == ["Ebm", "Ab", "Db"]
    assert "Db" in suggest_chords(4, key="Db major")
    assert suggest_chords(4, key="C major") == ["C", "G", "Am", "F"]
    assert len(COMMON_PROGRESSIONS) >= 4
    with pytest.raises(ValueError):
        engine.suggest_chords(0)


def test_analyze_melody_inputs(tmp_path):
    engine = HarmonyEngine("C major")
    notes = [Note(0, 1, 60), Note(1, 1, 64), Note(2, 0.5, 67)]
    result = engine.analyze_melody(notes)
    assert result.pitch_classes == [0, 4, 7]
    assert (result.low_pitch, result.high_pitch) == (60, 67)
    assert result.note_names == ["C4", "E4", "G4"]

    tuples = engine.analyze_melody([(0.0, 1.0, 60), (1.0, 0.5, 63)])
    assert tuples.pitch_classes == [0, 3]
    assert tuples.note_names == ["C4", "D#4"]
    flat_engine = HarmonyEngine("Db major")
    assert flat_engine.analyze_melody([(0.0, 1.0, 63)]).note_names == ["Eb4"]

    path = tmp_path / "melody.mid"
    write_midi(path, notes, bpm=120)
    from_file = analyze_melody(path, key="C major")
    assert len(from_file.notes) == 3
    assert from_file.note_names == ["C4", "E4", "G4"]


def test_generate_bassline_patterns():
    engine = HarmonyEngine("C major", bpm=120, beats_per_bar=4)
    chords = ["C", "G", "Am", "F"]
    roots = engine.generate_bassline(chords, octave=2, pattern="roots")
    assert [n.pitch for n in roots] == [36, 43, 45, 41]
    assert [n.start for n in roots] == [0, 4, 8, 12]
    assert all(n.duration == 4 for n in roots)

    fifths = engine.generate_bassline(chords, octave=2, pattern="root_fifth")
    assert len(fifths) == 8
    assert [n.pitch for n in fifths[:4]] == [36, 43, 43, 50]
    assert [n.start for n in fifths[:4]] == [0, 2, 4, 6]

    pulse = engine.generate_bassline(["C"], octave=3, pattern="pulse")
    assert len(pulse) == 8
    assert all(n.pitch == 48 and n.duration == 0.5 for n in pulse)

    default = generate_bassline(key="C major")
    assert len(default) == 4
    with pytest.raises(ValueError):
        engine.generate_bassline(["C"], pattern="walk")
    with pytest.raises(ValueError):
        engine.generate_bassline(["C"], bars_per_chord=0)

    # 3/4 meter: one bar per chord, root + fifth split the bar in half.
    waltz = HarmonyEngine("C major", beats_per_bar=3).generate_bassline(["C"], pattern="root_fifth")
    assert [(n.start, n.duration) for n in waltz] == [(0.0, 1.5), (1.5, 1.5)]


def test_generate_voicings_and_inversions():
    assert generate_voicings("C", octave=4) == [60, 64, 67]
    assert generate_voicings("C", inversion=1, octave=4) == [64, 67, 72]
    assert generate_voicings("C", inversion=2, octave=4) == [67, 72, 76]
    assert generate_voicings("Cmaj7", inversion=1, octave=4) == [64, 67, 71, 72]
    assert generate_voicings(parse_chord("Am7"), inversion=1, octave=4) == [72, 76, 79, 81]
    with pytest.raises(ValueError):
        generate_voicings("C", inversion=3)
    with pytest.raises(ValueError):
        generate_voicings("C", inversion=-1)


def test_detect_dissonance():
    engine = HarmonyEngine("C major")
    melody = [Note(0, 1, 60), Note(1, 1, 61), Note(2, 1, 62), Note(3, 1, 63)]
    clashes = engine.detect_dissonance(melody, "C")
    assert [c["pitch"] for c in clashes] == [61, 63]
    first = clashes[0]
    assert first["chord"] == "C"
    assert first["time"] == 1.0
    assert first["interval_semitones"] == 1
    assert "name" in first and "reason" in first

    # A diatonic passing tone that is not a chord tone is not a clash at 1 semitone.
    assert detect_dissonance([(0, 1, 62)], "C", key="C major") == []
    # Strict threshold flags out-of-key tones even when farther than a semitone.
    strict = engine.detect_dissonance([Note(0, 1, 61)], "C", max_interval_semitones=0)
    assert strict and "non-diatonic" in str(strict[0]["reason"])


def test_transpose_engine_and_progressions():
    engine = HarmonyEngine("Db major", bpm=96, beats_per_bar=3)
    moved = engine.transpose("E major")
    assert isinstance(moved, HarmonyEngine)
    assert moved.key == "E major"
    assert moved.bpm == 96 and moved.beats_per_bar == 3
    assert engine.key == "Db major"

    c_engine = HarmonyEngine("C major")
    assert c_engine.to_key(["C", "G", "Am", "F"], "D major") == ["D", "A", "Bm", "G"]
    assert HarmonyEngine("Db major").to_key(["Dbmaj7", "Ab", "Bbm7", "Gbmaj7"], "C major") == [
        "Cmaj7",
        "G",
        "Am7",
        "Fmaj7",
    ]
    assert c_engine.transpose_progression(["C", "G", "Am", "F"], 2) == [
        "D",
        "A",
        "Bm",
        "G",
    ]
    assert to_key(["C", "G", "Am", "F"], "D major", source_key="C major") == [
        "D",
        "A",
        "Bm",
        "G",
    ]
    assert transpose_progression(["C", "G"], 2, key="C major") == ["D", "A"]
