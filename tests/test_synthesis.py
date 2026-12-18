"""Synthesis tests: envelopes, oscillators, drum hits, pattern rendering."""

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.midi import Note
from toikhoi_kit.synthesis import (
    DRUM_NOTES,
    adsr,
    drum_hit,
    drum_name_for_pitch,
    noise,
    render_drum_pattern,
    saw,
    sine,
    square,
    synth_note,
)


def test_adsr_shape_and_validation():
    env = adsr(9600, attack_ms=5, decay_ms=50, sustain=0.5, release_ms=50, sample_rate=48000)
    assert env.dtype == np.float32
    assert env.shape == (9600,)
    assert 0.0 <= float(env.min()) <= float(env.max()) <= 1.0
    assert env[0] == 0.0
    assert env[-1] == pytest.approx(0.0, abs=1e-5)
    assert env[4800] == pytest.approx(0.5, abs=0.05)
    assert adsr(0, sample_rate=8000).shape == (0,)
    with pytest.raises(ValueError):
        adsr(-1)
    with pytest.raises(ValueError):
        adsr(100, attack_ms=-1)
    with pytest.raises(ValueError):
        adsr(100, sample_rate=0)


def test_oscillators_and_noise():
    sr = 8000
    for fn in (sine, saw, square):
        buf = fn(220.0, 0.25, sr)
        assert isinstance(buf, AudioBuffer)
        assert buf.channels == 1
        assert buf.sample_rate == sr
        assert buf.frames == 2000
        assert buf.peak <= 1.001
    assert np.allclose(
        sine(220, 0.1, sr).data, np.sin(2 * np.pi * 220 * np.arange(800) / sr), atol=1e-5
    )
    n1 = noise(0.1, sr, seed=3)
    n2 = noise(0.1, sr, seed=3)
    n3 = noise(0.1, sr, seed=4)
    assert np.array_equal(n1.data, n2.data)
    assert not np.array_equal(n1.data, n3.data)
    with pytest.raises(ValueError):
        sine(-1, 0.1, sr)
    with pytest.raises(ValueError):
        saw(100, -1, sr)


def test_synth_note_waveforms_and_envelope():
    sr = 8000
    for wave in ("sine", "saw", "square", "noise"):
        note = synth_note(220, 0.2, waveform=wave, sample_rate=sr, velocity=100)
        assert note.frames == 1600
        assert note.duration == pytest.approx(0.2)
        assert note.peak <= 1.0
        assert abs(note.data[0, 0]) < 1e-4
        assert abs(note.data[0, -1]) < 1e-4
    with pytest.raises(ValueError):
        synth_note(220, 0, sample_rate=sr)
    with pytest.raises(ValueError):
        synth_note(220, 0.2, waveform="triangle", sample_rate=sr)


def test_drum_hit_kinds_deterministic_and_scaled():
    sr = 8000
    for kind in (
        "kick",
        "snare",
        "clap",
        "hihat",
        "open_hat",
        "crash",
        "ride",
        "tom",
        "tom_low",
        "rim",
    ):
        a = drum_hit(kind, sample_rate=sr, velocity=100, seed=7)
        b = drum_hit(kind, sample_rate=sr, velocity=100, seed=7)
        assert isinstance(a, AudioBuffer) and a.channels == 1
        assert a.frames > 0 and a.peak <= 0.901
        assert np.array_equal(a.data, b.data)
    loud = drum_hit("kick", sample_rate=sr, velocity=127, seed=1)
    soft = drum_hit("kick", sample_rate=sr, velocity=64, seed=1)
    assert loud.peak > soft.peak * 1.5
    assert drum_hit("kick", sample_rate=sr, velocity=0).peak == 0.0
    with pytest.raises(ValueError):
        drum_hit("cowbell", sample_rate=sr)
    with pytest.raises(ValueError):
        drum_hit("kick", sample_rate=sr, velocity=128)


def test_drum_pitch_mapping():
    assert DRUM_NOTES["kick"] == 36
    assert DRUM_NOTES["tom_low"] == 45
    for name, pitch in DRUM_NOTES.items():
        assert drum_name_for_pitch(pitch) == name
    assert drum_name_for_pitch(35) == "kick"
    assert drum_name_for_pitch(40) == "snare"
    assert drum_name_for_pitch(999) is None


def test_render_drum_pattern_exact_length_and_kit(tmp_path):
    sr = 8000
    events = [Note(0.0, 0.25, 36), Note(1.0, 0.25, 38), Note(1.5, 0.25, 42)]
    # 120 bpm, 0.5 bars = 1.0 s = 8000 frames
    out = render_drum_pattern(events, bpm=120, bars=0.5, sample_rate=sr, channels=2)
    assert out.sample_rate == sr and out.channels == 2
    assert out.frames == sr
    assert out.peak > 0.0
    assert out.rms_db > -40
    again = render_drum_pattern(events, bpm=120, bars=0.5, sample_rate=sr, channels=2)
    assert np.array_equal(out.data, again.data)
    mono = render_drum_pattern(events, bpm=120, bars=0.5, sample_rate=sr, channels=1)
    assert mono.channels == 1 and mono.frames == sr

    # Unknown pitch is skipped; zero bars yields empty buffer.
    unknown = render_drum_pattern([Note(0, 0.25, 100)], bpm=120, bars=0.5, sample_rate=sr)
    assert unknown.peak == 0.0
    empty = render_drum_pattern(events, bpm=120, bars=0, sample_rate=sr)
    assert empty.frames == 0

    # Kit accepts AudioBuffer or file path and keeps the exact output length.
    hit = AudioBuffer(np.ones((1, 400), dtype=np.float32) * 0.5, sr)
    path = hit.save(tmp_path / "kick.wav")
    mixed = render_drum_pattern(
        [Note(0, 0.25, 36)],
        bpm=120,
        bars=0.25,
        sample_rate=sr,
        channels=1,
        kit={"kick": path},
    )
    assert mixed.frames == 4000
    assert mixed.data[0, 0] == pytest.approx(0.5 * 100 / 127, abs=1e-3)
    with pytest.raises(ValueError):
        render_drum_pattern(events, bpm=0, bars=1, sample_rate=sr)
