"""Tests for mixing utilities."""

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer, AutomationPoint
from toikhoi_kit.mixing import (
    GAIN_STAGE_MAX_DB,
    analyze_mix,
    apply_automation,
    apply_gain_stage,
    gain_stage,
    mix_tracks,
    sidechain_duck,
)


def _constant(amplitude: float, seconds: float, sr: int = 8000, channels: int = 1) -> AudioBuffer:
    frames = max(1, round(seconds * sr))
    return AudioBuffer(np.full((channels, frames), amplitude, dtype=np.float32), sr)


def test_gain_stage_and_apply():
    quiet = AudioBuffer(np.full((1, 800), 0.1, dtype=np.float32), 8000)  # -20 dB RMS
    silent = AudioBuffer.silence(0.1, sr=8000)
    very_quiet = AudioBuffer(np.full((1, 800), 1e-4, dtype=np.float32), 8000)
    loud = AudioBuffer(np.full((1, 800), 0.9, dtype=np.float32), 8000)
    tracks = {"quiet": quiet, "silent": silent, "very_quiet": very_quiet, "loud": loud}
    original = quiet.data.copy()
    gains = gain_stage(tracks, target_rms_db=-18.0)
    assert gains["quiet"] == pytest.approx(2.0, abs=0.01)
    assert gains["silent"] == 0.0
    assert gains["very_quiet"] == pytest.approx(GAIN_STAGE_MAX_DB)
    assert gains["loud"] < 0

    staged = apply_gain_stage(tracks, target_rms_db=-18.0)
    assert staged["quiet"].rms_db == pytest.approx(-18.0, abs=0.05)
    assert staged["loud"].rms_db == pytest.approx(-18.0, abs=0.05)
    assert staged["silent"].rms_db == pytest.approx(-120.0, abs=0.1)
    assert np.allclose(staged["silent"].data, 0.0)
    assert np.array_equal(quiet.data, original)
    assert staged["quiet"] is not quiet


def test_sidechain_ducks_only_during_trigger_burst():
    sr = 8000
    target = _constant(0.5, 1.0, sr=sr, channels=2)
    frames = target.frames
    trig = np.zeros(frames, dtype=np.float32)
    start, end = int(0.3 * sr), int(0.5 * sr)
    trig[start:end] = 0.8
    trigger = AudioBuffer(trig, sr)

    out = sidechain_duck(target, trigger, depth_db=-6.0, attack_ms=5.0, release_ms=20.0)
    assert out.frames == target.frames and out.channels == 2 and out.sample_rate == sr
    original = target.data.copy()
    assert np.array_equal(target.data, original)

    ratio = out.data / target.data
    early = ratio[:, : int(0.25 * sr)]
    assert np.allclose(early, 1.0, atol=1e-5)
    middle = ratio[0, int(0.4 * sr) : end]
    expected = 10 ** (-6.0 / 20.0)
    assert np.allclose(middle, expected, atol=0.02)
    assert np.all(ratio[1] == pytest.approx(ratio[0]))
    late = ratio[:, int(0.75 * sr) :]
    assert np.allclose(late, 1.0, atol=1e-3)
    assert out.rms_db < target.rms_db


def test_sidechain_edge_cases():
    target = _constant(0.5, 0.2)
    silent = AudioBuffer.silence(0.2, sr=8000)
    # No trigger above threshold leaves target untouched.
    below = AudioBuffer(np.full((1, 1600), 1e-4, dtype=np.float32), 8000)
    out = sidechain_duck(target, below)
    assert np.array_equal(out.data, target.data) and out is not target

    # depth 0 returns a copy.
    loud = AudioBuffer(np.ones((1, 1600), dtype=np.float32), 8000)
    zero = sidechain_duck(target, loud, depth_db=0.0)
    assert np.array_equal(zero.data, target.data) and zero is not target

    # Trigger at another sample rate and length is resampled/aligned.
    short_trigger = _constant(0.9, 0.1, sr=4000)
    ducked = sidechain_duck(target, short_trigger, attack_ms=0.0, release_ms=5.0)
    assert ducked.frames == target.frames
    assert ducked.data[0, 0] == pytest.approx(target.data[0, 0] * 10 ** (-6 / 20), rel=0.03)
    assert ducked.data[0, -1] == pytest.approx(target.data[0, -1], rel=1e-3)

    with pytest.raises(ValueError):
        sidechain_duck(target, loud, depth_db=3.0)
    with pytest.raises(ValueError):
        sidechain_duck(target, loud, attack_ms=-1.0)
    # Silent target/trigger is fine.
    assert np.allclose(sidechain_duck(silent, loud).data, 0.0)


def test_apply_automation_ramp_and_hold():
    sr = 8000
    buffer = _constant(0.5, 1.0, sr=sr)
    out = apply_automation(buffer, [(0.0, -6.0), (1.0, 0.0)])
    assert out.sample_rate == sr and out.frames == buffer.frames
    assert out.data[0, 0] == pytest.approx(0.5 * 10 ** (-6 / 20), rel=1e-4)
    mid = out.data[0, int(0.5 * sr)]
    assert mid == pytest.approx(0.5 * 10 ** (-3 / 20), rel=1e-3)
    assert out.data[0, -1] == pytest.approx(0.5, rel=1e-4)
    assert np.array_equal(buffer.data, _constant(0.5, 1.0, sr=sr).data)

    # Hold first/last outside the point range.
    held = apply_automation(buffer, [AutomationPoint(time=0.2, value=-6.0), (0.4, -6.0)])
    assert held.data[0, 0] == pytest.approx(0.5 * 10 ** (-6 / 20), rel=1e-4)
    assert held.data[0, -1] == pytest.approx(0.5 * 10 ** (-6 / 20), rel=1e-4)

    # Empty points -> default gain (or untouched at 0 dB).
    flat = apply_automation(buffer, [])
    assert np.array_equal(flat.data, buffer.data)
    boosted = apply_automation(buffer, [], default_db=6.0)
    assert boosted.data[0, 0] == pytest.approx(0.5 * 10 ** (6 / 20), rel=1e-4)

    # Mapping points with a parameter field are filtered by parameter.
    pts = [
        {"time": 0.0, "parameter": "gain_db", "value": -6.0},
        {"time": 0.5, "parameter": "pan", "value": 1.0},
    ]
    mapped = apply_automation(buffer, pts)
    assert mapped.data[0, -1] == pytest.approx(0.5 * 10 ** (-6 / 20), rel=1e-4)

    with pytest.raises(ValueError):
        apply_automation(buffer, [(0.0, -3.0)], parameter="pan")
    with pytest.raises(ValueError):
        apply_automation(buffer, [{"value": -3.0}])
    with pytest.raises(ValueError):
        apply_automation(buffer, ["bad"])  # type: ignore[list-item]


def test_mix_tracks_aligns_rates_channels_lengths_and_gains():
    mono = _constant(0.1, 0.1, sr=8000, channels=1)
    stereo = _constant(0.2, 0.2, sr=16000, channels=2)
    mixed = mix_tracks({"mono": mono, "stereo": stereo})
    assert mixed.sample_rate == 16000
    assert mixed.frames == 3200
    assert mixed.channels == 2
    # mono resampled to 16000 => 1600 frames on channel 0 (core pads wider mixes);
    # stereo channel 1 carries only the stereo track.
    assert mixed.data[0, 400] == pytest.approx(0.3, abs=0.02)
    assert mixed.data[1, 400] == pytest.approx(0.2, abs=0.02)
    assert mixed.data[0, 2000] == pytest.approx(0.2, abs=1e-4)

    gained = mix_tracks({"mono": mono, "stereo": stereo}, gains_db={"mono": -6.0})
    assert gained.data[0, 2000] == pytest.approx(0.2, abs=1e-4)
    assert gained.data[0, 400] == pytest.approx(0.1 * 10 ** (-6 / 20) + 0.2, abs=0.02)

    with pytest.raises(ValueError):
        mix_tracks({})
    with pytest.raises(ValueError):
        mix_tracks({"mono": mono}, gains_db={"other": 1.0})


def test_mix_tracks_target_rms_and_analyze_mix():
    quiet = _constant(0.05, 0.2, sr=8000)
    loud = _constant(0.5, 0.2, sr=8000)
    staged = apply_gain_stage({"a": quiet, "b": loud}, target_rms_db=-18.0)
    assert staged["a"].rms_db == pytest.approx(-18.0, abs=0.05)
    assert staged["b"].rms_db == pytest.approx(-18.0, abs=0.05)

    mixed = mix_tracks({"a": quiet, "b": loud}, target_rms_db=-18.0)
    # Two equal-RMS constant signals sum to +6.02 dB over the target.
    assert mixed.rms_db == pytest.approx(-18.0 + 6.02, abs=0.1)

    report = analyze_mix({"a": quiet, "b": loud})
    assert set(report) == {"tracks", "mix"}
    assert set(report["tracks"]) == {"a", "b"}
    for key in ("rms_db", "peak_db", "lufs", "duration", "channels", "sample_rate"):
        assert key in report["tracks"]["a"]
        assert key in report["mix"]
    assert report["tracks"]["a"]["rms_db"] == pytest.approx(-26.02, abs=0.05)
    assert report["mix"]["duration"] == pytest.approx(0.2)
    assert report["mix"]["rms_db"] > report["tracks"]["a"]["rms_db"]
    with pytest.raises(ValueError):
        analyze_mix({})
