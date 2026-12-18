"""Rhythm tests: DrumPattern, humanization, MIDI export, rendering, presets."""

import numpy as np
import pytest

from toikhoi_kit.midi import read_midi
from toikhoi_kit.rhythm import DrumPattern, list_presets, load_preset


def test_pattern_steps_to_events_and_validation():
    p = DrumPattern(bpm=120, bars=2, steps_per_bar=16, beats_per_bar=4)
    p.kick([0, 8]).snare(4).clap([12]).hihat(range(0, 16, 2))
    p.set("tom_high", 10, velocity=90)
    events = p.events()
    kicks = [n for n in events if n.pitch == 36]
    assert [n.start for n in kicks] == [0.0, 2.0]
    assert all(n.duration == 0.25 for n in events)
    snare = next(n for n in events if n.pitch == 38)
    assert snare.start == 1.0 and snare.velocity == 100
    tom = next(n for n in events if n.pitch == 50)
    assert tom.start == 2.5 and tom.velocity == 90
    assert len([n for n in events if n.pitch == 42]) == 8

    with pytest.raises(ValueError):
        p.kick(32)
    with pytest.raises(ValueError):
        p.kick(-1)
    with pytest.raises(ValueError):
        p.kick(1.5)
    with pytest.raises(ValueError):
        p.set("cowbell", 0)
    with pytest.raises(ValueError):
        p.tom(0, name="snare")
    with pytest.raises(ValueError):
        p.set("kick", 0, velocity=200)
    assert p.tom(2, name="tom_mid") is p
    assert any(n.pitch == 47 and n.start == 0.5 for n in p.events())


def test_humanize_is_deterministic_and_non_mutating():
    p = DrumPattern(bpm=120, bars=1).kick([0, 4, 8]).snare([4, 12]).hihat([0, 1, 2, 3])
    base = p.events()
    h1 = p.humanize(timing_ms=10.0, velocity_percent=15.0, seed=42)
    h2 = p.humanize(timing_ms=10.0, velocity_percent=15.0, seed=42)
    h3 = p.humanize(timing_ms=10.0, velocity_percent=15.0, seed=43)
    assert h1 is not p
    assert p.events() == base
    e1, e2, e3 = h1.events(), h2.events(), h3.events()
    assert e1 == e2
    assert e1 != e3
    assert len(e1) == len(base)
    for note in e1:
        assert note.start >= 0.0
        assert 1 <= note.velocity <= 127
        # offsets stay within +/- timing_ms converted to beats at 120 bpm
        max_offset = (10.0 / 1000.0) * (120.0 / 60.0)
        base_note = min(base, key=lambda b: (abs(b.pitch - note.pitch), abs(b.start - note.start)))
        assert abs(note.start - base_note.start) <= max_offset + 1e-6
    # Extreme humanization still clamps velocity and non-negative start.
    hard = p.humanize(timing_ms=1000.0, velocity_percent=100.0, seed=1).events()
    assert all(n.start >= 0.0 and 1 <= n.velocity <= 127 for n in hard)
    with pytest.raises(ValueError):
        p.humanize(timing_ms=-1)
    with pytest.raises(ValueError):
        p.humanize(velocity_percent=101)


def test_export_midi_roundtrip(tmp_path):
    p = DrumPattern(bpm=100, bars=1).kick([0, 8]).snare([4, 12])
    out = p.export_midi(tmp_path / "beat.mid")
    assert out.exists()
    clip = read_midi(out)
    assert clip.bpm == pytest.approx(100.0, abs=0.01)
    pitches = sorted(n.pitch for n in clip.notes)
    assert pitches == [36, 36, 38, 38]
    starts = sorted(round(n.start, 4) for n in clip.notes)
    assert starts == [0, 1, 2, 3]


def test_render_pattern_and_presets():
    p = DrumPattern(bpm=240, bars=1, steps_per_bar=8, beats_per_bar=4)
    p.kick([0, 4]).snare([2, 6]).hihat([0, 2, 4, 6])
    out = p.render(sample_rate=48000)
    # 1 bar at 240 bpm = 1.0 s
    assert out.frames == 48000
    assert out.channels == 2
    assert out.peak > 0.0
    assert np.array_equal(out.data, p.render(sample_rate=48000).data)
    mono = p.render(sample_rate=48000, channels=1)
    assert mono.channels == 1 and mono.frames == 48000

    names = list_presets()
    assert names == sorted(
        ["bedroom_pop", "minimal_rnb", "half_time", "pop_ballad", "lofi", "ambient_pop"]
    )
    preset = load_preset("bedroom_pop")
    assert preset.bpm == 108 and preset.bars == 2
    assert len(preset.events()) > 0
    override = load_preset("lofi", bpm=90, bars=1)
    assert override.bpm == 90 and override.bars == 1
    assert all(n.start < override.bars * override.beats_per_bar for n in override.events())
    with pytest.raises(ValueError) as excinfo:
        load_preset("nope")
    assert "bedroom_pop" in str(excinfo.value)
