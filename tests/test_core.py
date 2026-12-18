"""Core foundation tests."""

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer, TempoMap, mix_buffers, seconds_to_samples
from toikhoi_kit.core.timebase import (
    SUPERCLOCK_PER_SECOND,
    bars_to_samples,
    seconds_to_superclocks,
    superclocks_to_seconds,
)


def test_audiobuffer_roundtrip_and_info(tmp_path):
    sr = 16_000
    t = np.arange(sr, dtype=np.float32) / sr
    tone = 0.5 * np.sin(2 * np.pi * 440 * t)
    stereo = np.vstack([tone, tone * 0.5])
    buf = AudioBuffer(stereo, sr)
    assert buf.channels == 2
    assert buf.frames == sr
    assert buf.duration == pytest.approx(1.0)
    assert buf.peak_db == pytest.approx(-6.02, abs=0.05)

    out = buf.save(tmp_path / "tone.wav")
    loaded = AudioBuffer.load(out)
    assert loaded.sample_rate == sr
    assert loaded.channels == 2
    assert np.allclose(loaded.data, buf.data, atol=1e-4)


def test_audiobuffer_nondestructive_processing():
    buf = AudioBuffer.noise(0.5, sr=8000, channels=2, seed=1)
    original = buf.data.copy()
    trimmed = buf.trim(0.1, 0.3)
    assert trimmed.frames == 1600
    assert buf.frames == 4000 and np.array_equal(buf.data, original)
    assert buf.with_gain(6.0).peak == pytest.approx(buf.peak * 10 ** (6 / 20), rel=1e-5)
    normalized = buf.normalize(-3.0)
    assert normalized.peak_db == pytest.approx(-3.0, abs=1e-3)
    assert buf.resample(16_000).sample_rate == 16_000
    mono = buf.to_mono()
    assert mono.channels == 1
    assert buf.to_stereo().channels == 2
    assert np.allclose(buf.reverse().reverse().data, buf.data)
    faded = buf.fade_in(5).fade_out(5)
    assert abs(faded.data[0, 0]) < 1e-6 and abs(faded.data[0, -1]) < 1e-6
    dc = AudioBuffer(np.full((1, 100), 0.25, dtype=np.float32), 8000)
    assert np.allclose(dc.remove_dc_offset().data, 0.0)


def test_tempo_map_and_timebase():
    tm = TempoMap(bpm=134)
    assert tm.samples_per_bar == pytest.approx(48000 * 60 / 134 * 4)
    assert tm.bars_to_samples(2) == round(48000 * 60 / 134 * 8)
    assert tm.seconds_to_beats(60 / 134) == pytest.approx(1.0)
    assert seconds_to_samples(1.0) == 48000
    assert bars_to_samples(1, 120) == 96000
    assert superclocks_to_seconds(seconds_to_superclocks(1.5)) == pytest.approx(1.5)
    assert seconds_to_superclocks(1.0) == SUPERCLOCK_PER_SECOND


def test_mix_buffers_aligns_gains_and_lengths():
    a = AudioBuffer(np.ones((1, 100), dtype=np.float32), 8000)
    b = AudioBuffer(np.ones((1, 200), dtype=np.float32), 8000)
    mixed = mix_buffers([a, b], gains_db=[0.0, -6.0])
    assert mixed.frames == 200
    assert mixed.data[0, 50] == pytest.approx(1 + 10 ** (-6 / 20), rel=1e-5)
    assert mixed.data[0, 150] == pytest.approx(10 ** (-6 / 20), rel=1e-5)
    with pytest.raises(ValueError):
        mix_buffers([])
