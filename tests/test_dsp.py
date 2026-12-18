"""DSP layer tests using short synthetic audio."""

import numpy as np
import pytest

from toikhoi_kit import dsp
from toikhoi_kit.core import AudioBuffer


def _tone(sr=16_000, seconds=1.0, hz=440.0, amp=0.5):
    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    return AudioBuffer((amp * np.sin(2 * np.pi * hz * t)).astype(np.float32), sr)


def _clicks(sr=16_000, times=(0.2, 0.5, 0.8), seconds=1.0):
    data = np.zeros(round(sr * seconds), dtype=np.float32)
    length = int(0.03 * sr)
    burst_t = np.arange(length, dtype=np.float32) / sr
    burst = 0.7 * np.sin(2 * np.pi * 1000 * burst_t) * np.exp(-burst_t / 0.005)
    for t0 in times:
        start = round(t0 * sr)
        data[start : start + length] += burst.astype(np.float32)
    return AudioBuffer(data, sr)


def test_filters_attenuate_pass_and_validate():
    low_tone = _tone(hz=200.0)
    high_tone = _tone(hz=4000.0)
    mid_tone = _tone(hz=440.0)

    assert dsp.lowpass(high_tone, 1500).rms < high_tone.rms * 0.15
    assert dsp.lowpass(low_tone, 1500).rms > low_tone.rms * 0.9
    assert dsp.highpass(low_tone, 1500).rms < low_tone.rms * 0.1
    assert dsp.highpass(high_tone, 1500).rms > high_tone.rms * 0.9
    assert dsp.bandpass(mid_tone, 300, 700).rms > mid_tone.rms * 0.7
    assert dsp.bandpass(high_tone, 300, 700).rms < high_tone.rms * 0.1
    assert dsp.notch(mid_tone, 440, q=30).rms < mid_tone.rms * 0.3

    # Cutoff at/above Nyquist passes through unchanged; short clips are safe.
    above = dsp.lowpass(mid_tone, 9000)
    assert np.allclose(above.data, mid_tone.data)
    short = AudioBuffer.silence(0.02, sr=8000)
    for fn in (dsp.lowpass, dsp.highpass, dsp.notch):
        out = fn(short, 1000)
        assert isinstance(out, AudioBuffer) and out.frames == short.frames
    assert dsp.bandpass(short, 100, 1000).frames == short.frames

    original = mid_tone.data.copy()
    dsp.lowpass(mid_tone, 500)
    assert np.array_equal(mid_tone.data, original)

    for bad in (0.0, -100.0, float("nan")):
        with pytest.raises(ValueError):
            dsp.lowpass(mid_tone, bad)
        with pytest.raises(ValueError):
            dsp.highpass(mid_tone, bad)
        with pytest.raises(ValueError):
            dsp.notch(mid_tone, bad)
    with pytest.raises(ValueError):
        dsp.lowpass(mid_tone, 1000, order=0)
    with pytest.raises(ValueError):
        dsp.bandpass(mid_tone, 800, 300)
    with pytest.raises(ValueError):
        dsp.notch(mid_tone, 440, q=0.0)
    with pytest.raises(ValueError):
        dsp.lowpass("not audio", 1000)


def test_dynamics_compress_limit_gate():
    loud = _tone(amp=0.5)
    compressed = dsp.compress(loud, threshold_db=-18.0, ratio=3.0)
    assert compressed.rms < loud.rms * 0.75
    assert compressed.sample_rate == loud.sample_rate
    assert compressed.channels == loud.channels
    made_up = dsp.compress(loud, makeup_db=6.0)
    assert made_up.rms == pytest.approx(compressed.rms * 2.0, rel=0.02)

    quiet = _tone(amp=0.005)
    assert dsp.compress(quiet).rms < quiet.rms * 1.05

    peaking = AudioBuffer(np.array([[0.5, -2.0, 2.0]], dtype=np.float32), 16_000)
    limited = dsp.limit(peaking, ceiling_db=-6.0)
    assert limited.peak_db == pytest.approx(-6.0, abs=1e-3)
    assert limited.data[0, 0] == pytest.approx(0.5)
    assert limited.data[0, 1] == pytest.approx(-10 ** (-6 / 20), rel=1e-4)
    assert np.allclose(dsp.limit(peaking, 10.0).data, peaking.data)

    loud_noise = AudioBuffer.noise(0.5, sr=8000, seed=0).with_gain(20.0)
    quiet_noise = AudioBuffer.noise(0.5, sr=8000, seed=0).with_gain(-70.0)
    gated_loud = dsp.gate(loud_noise, threshold_db=-45.0)
    gated_quiet = dsp.gate(quiet_noise, threshold_db=-45.0)
    assert gated_loud.rms > loud_noise.rms * 0.5
    assert gated_quiet.rms_db < -80.0

    original = loud.data.copy()
    dsp.compress(loud)
    dsp.limit(loud)
    dsp.gate(loud)
    assert np.array_equal(loud.data, original)

    short = AudioBuffer.silence(0.02, sr=8000, channels=2)
    for out in (dsp.compress(short), dsp.limit(short), dsp.gate(short)):
        assert out.frames == short.frames and out.channels == 2
    with pytest.raises(ValueError):
        dsp.compress(loud, ratio=0.5)
    with pytest.raises(ValueError):
        dsp.compress(loud, attack_ms=-1.0)
    with pytest.raises(ValueError):
        dsp.gate(loud, ratio=0.5)
    with pytest.raises(ValueError):
        dsp.limit(loud, ceiling_db=float("inf"))


def test_envelope_adsr_follow_apply():
    env = dsp.adsr(1000, 0.01, 0.02, 0.5, 0.02, sample_rate=10_000)
    assert env.shape == (1000,)
    assert env.dtype == np.float32
    assert env[0] == pytest.approx(0.0)
    assert env.max() == pytest.approx(1.0, abs=1e-4)
    assert env[500] == pytest.approx(0.5, abs=1e-4)
    assert env[-1] == pytest.approx(0.0)
    ms_env = dsp.adsr(
        100, attack_ms=10, decay_ms=10, sustain=0.5, release_ms=10, sample_rate=1000
    )
    s_env = dsp.adsr(100, 0.01, 0.01, 0.5, 0.01, sample_rate=1000)
    assert np.allclose(ms_env, s_env)
    assert dsp.adsr(0, sample_rate=1000).size == 0
    with pytest.raises(ValueError):
        dsp.adsr(-1)
    with pytest.raises(ValueError):
        dsp.adsr(100, 0.01, attack_ms=10)
    with pytest.raises(ValueError):
        dsp.adsr(100, -0.01)
    with pytest.raises(ValueError):
        dsp.adsr(100, sustain=1.5)

    tone = _tone()
    follow = dsp.envelope_follow(tone, attack_ms=5.0, release_ms=80.0)
    assert follow.shape == (tone.frames,)
    assert follow.dtype == np.float32
    assert follow.min() >= 0.0
    assert 0.2 < follow.max() < 0.6
    silent = AudioBuffer.silence(0.05, sr=8000)
    assert np.all(dsp.envelope_follow(silent) == 0.0)
    with pytest.raises(ValueError):
        dsp.envelope_follow(tone, attack_ms=-1.0)

    ones = np.ones(tone.frames, dtype=np.float32)
    zeros = np.zeros(tone.frames, dtype=np.float32)
    assert np.allclose(dsp.apply_envelope(tone, ones).data, tone.data)
    assert np.allclose(dsp.apply_envelope(tone, zeros).data, 0.0)
    assert np.allclose(dsp.apply_envelope(tone, zeros, amount=0.0).data, tone.data)
    half = dsp.apply_envelope(tone, zeros, amount=0.5)
    assert np.allclose(half.data, tone.data * 0.5)
    with pytest.raises(ValueError):
        dsp.apply_envelope(tone, ones, amount=1.5)
    with pytest.raises(ValueError):
        dsp.apply_envelope(tone, ones[np.newaxis, :])
    with pytest.raises(ValueError):
        dsp.apply_envelope(tone, np.full(tone.frames, np.nan))


def test_spatial_pan_mid_side_and_width():
    mono = _tone(hz=440.0, amp=0.5)
    left = dsp.pan(mono, -1.0)
    right = dsp.pan(mono, 1.0)
    center = dsp.pan(mono, 0.0)
    assert left.channels == 2 and right.channels == 2
    assert left.peak == pytest.approx(0.5, rel=1e-3)
    assert right.peak == pytest.approx(0.5, rel=1e-3)
    assert np.max(np.abs(left.data[1])) < 1e-6
    assert np.max(np.abs(right.data[0])) < 1e-6
    assert center.data[0, 100] == pytest.approx(
        mono.data[0, 100] * np.sqrt(0.5), rel=1e-3
    )
    assert np.allclose(center.data[0], center.data[1])
    with pytest.raises(ValueError):
        dsp.pan(mono, 1.5)

    s = mono.data[0]
    stereo = AudioBuffer(np.vstack([s, 0.5 * s]), mono.sample_rate)
    mid, side = dsp.mid_side(stereo)
    assert mid.channels == 1 and side.channels == 1
    assert np.allclose(mid.data[0], 0.75 * s)
    assert np.allclose(side.data[0], 0.25 * s)
    mono_mid, mono_side = dsp.mid_side(mono)
    assert np.allclose(mono_mid.data, mono.data)
    assert np.all(np.abs(mono_side.data) < 1e-7)

    wide = dsp.stereo_width(stereo, 2.0)
    assert np.allclose(wide.data[0] - wide.data[1], 2.0 * (stereo.data[0] - stereo.data[1]))
    narrow = dsp.stereo_width(stereo, 0.0)
    assert np.allclose(narrow.data[0], narrow.data[1])
    assert np.allclose(dsp.stereo_width(stereo, 1.0).data, stereo.data)
    assert np.allclose(dsp.stereo_width(mono, 2.0).data, mono.data)
    with pytest.raises(ValueError):
        dsp.stereo_width(stereo, -0.1)


def test_effects_reverb_delay_chorus_saturate():
    tone = _tone()
    rev_a = dsp.reverb(tone, wet=0.25, room=0.5, damping=0.5, seed=7)
    rev_b = dsp.reverb(tone, wet=0.25, room=0.5, damping=0.5, seed=7)
    rev_c = dsp.reverb(tone, wet=0.25, room=0.5, damping=0.5, seed=8)
    assert np.allclose(rev_a.data, rev_b.data)
    assert not np.allclose(rev_a.data, rev_c.data)
    assert rev_a.frames == tone.frames and rev_a.sample_rate == tone.sample_rate
    assert not np.allclose(rev_a.data, tone.data)
    assert np.allclose(dsp.reverb(tone, wet=0.0).data, tone.data)
    assert np.allclose(dsp.reverb(AudioBuffer.silence(0.1, sr=8000)).data, 0.0)
    assert dsp.reverb(AudioBuffer.silence(0.02, sr=8000), wet=0.3).frames == 160
    with pytest.raises(ValueError):
        dsp.reverb(tone, wet=1.5)
    with pytest.raises(ValueError):
        dsp.reverb(tone, seed=-1)

    sr = 8000
    impulse = AudioBuffer(np.array([[1.0] + [0.0] * 3999], dtype=np.float32), sr)
    echoed = dsp.delay(impulse, time_s=0.1, feedback=0.3, mix=0.5)
    assert echoed.frames == impulse.frames
    assert echoed.data[0, 0] == pytest.approx(0.5)
    assert echoed.data[0, 800] == pytest.approx(0.5)
    assert echoed.data[0, 1600] == pytest.approx(0.15)
    assert echoed.data[0, 2400] == pytest.approx(0.045)
    with pytest.raises(ValueError):
        dsp.delay(impulse, time_s=0.0)
    with pytest.raises(ValueError):
        dsp.delay(impulse, feedback=1.0)
    with pytest.raises(ValueError):
        dsp.delay(impulse, mix=-0.1)

    chorus_a = dsp.chorus(tone, depth=0.5, rate_hz=0.5, mix=0.3)
    chorus_b = dsp.chorus(tone, depth=0.5, rate_hz=0.5, mix=0.3)
    assert np.allclose(chorus_a.data, chorus_b.data)
    assert chorus_a.frames == tone.frames
    assert not np.allclose(chorus_a.data, tone.data)
    assert np.allclose(dsp.chorus(tone, mix=0.0).data, tone.data)
    with pytest.raises(ValueError):
        dsp.chorus(tone, rate_hz=-1.0)

    hot = AudioBuffer(np.array([[2.0, -3.0, 0.1]], dtype=np.float32), 8000)
    sat = dsp.saturate(hot, drive_db=6.0)
    assert np.all(np.abs(sat.data) <= 1.0)
    assert sat.data[0, 0] > 0.9 and sat.data[0, 1] < -0.9
    assert dsp.saturate(AudioBuffer.silence(0.02, sr=8000), 12.0).frames == 160
    with pytest.raises(ValueError):
        dsp.saturate(hot, drive_db=float("nan"))


def test_time_stretch_and_pitch_shift():
    sr = 16_000
    tone = _tone(sr=sr, seconds=1.0, hz=440.0, amp=0.4)
    stretched = dsp.time_stretch(tone, rate=2.0)
    assert stretched.sample_rate == sr
    assert stretched.frames == pytest.approx(tone.frames / 2.0, abs=64)
    assert np.allclose(dsp.time_stretch(tone, 1.0).data, tone.data)
    with pytest.raises(ValueError):
        dsp.time_stretch(tone, 0.0)

    shifted = dsp.pitch_shift(tone, semitones=12.0)
    assert shifted.frames == tone.frames and shifted.sample_rate == sr
    spectrum = np.abs(np.fft.rfft(shifted.data[0]))
    freqs = np.fft.rfftfreq(shifted.frames, 1.0 / sr)
    peak = freqs[int(np.argmax(spectrum))]
    assert peak == pytest.approx(880.0, abs=15.0)
    assert np.allclose(dsp.pitch_shift(tone, 0.0).data, tone.data)
    with pytest.raises(ValueError):
        dsp.pitch_shift(tone, float("inf"))

    short = AudioBuffer.silence(0.03, sr=sr, channels=2)
    assert dsp.time_stretch(short, 2.0).frames == short.frames
    assert dsp.pitch_shift(short, 5.0).frames == short.frames
    silence = AudioBuffer.silence(0.5, sr=sr)
    assert dsp.time_stretch(silence, 2.0).frames == pytest.approx(silence.frames / 2, abs=2)
    assert dsp.pitch_shift(silence, 5.0).frames == silence.frames


def test_detection_clipping_silence_transients():
    clip = AudioBuffer(np.array([[0.0, 0.5, 1.0, -1.2]], dtype=np.float32), 16_000)
    info = dsp.detect_clipping(clip)
    assert info.clipped is True and bool(info) is True
    assert info.count == 2
    assert info.max_over_db > 0.0
    quiet = dsp.detect_clipping(AudioBuffer(np.full((1, 10), 0.5, np.float32), 16_000))
    assert quiet.clipped is False and not quiet and quiet.count == 0
    assert dsp.detect_clipping(AudioBuffer.silence(0.01, sr=8000)).count == 0
    with pytest.raises(ValueError):
        dsp.detect_clipping(clip, threshold_db=float("nan"))

    sr = 16_000
    pieces = [
        np.zeros(1600, dtype=np.float32),
        np.full(3200, 0.2, dtype=np.float32),
        np.zeros(2400, dtype=np.float32),
        np.full(1600, 0.2, dtype=np.float32),
        np.zeros(800, dtype=np.float32),
    ]
    gapped = AudioBuffer(np.concatenate(pieces)[np.newaxis, :], sr)
    spans = dsp.detect_silence(gapped, threshold_db=-40.0, min_duration=0.05)
    assert len(spans) == 3
    assert spans[0] == pytest.approx((0.0, 0.1), abs=1e-4)
    assert spans[1] == pytest.approx((0.3, 0.45), abs=1e-4)
    assert spans[2] == pytest.approx((0.55, 0.6), abs=1e-4)
    assert len(dsp.detect_silence(gapped, min_duration=0.08)) == 2
    assert dsp.detect_silence(AudioBuffer.silence(0.02, sr=8000)) == []
    short_silence = dsp.detect_silence(
        AudioBuffer.silence(0.02, sr=8000), min_duration=0.01
    )
    assert len(short_silence) == 1
    assert short_silence[0][0] == pytest.approx(0.0)
    assert short_silence[0][1] == pytest.approx(0.02, abs=1e-4)
    with pytest.raises(ValueError):
        dsp.detect_silence(gapped, min_duration=-0.1)

    clicks = _clicks(sr=sr, times=(0.2, 0.5, 0.8))
    detected = dsp.detect_transients(clicks, sensitivity=0.5)
    assert len(detected) >= 3
    for target in (0.2, 0.5, 0.8):
        assert min(abs(t - target) for t in detected) < 0.05
    assert dsp.detect_transients(AudioBuffer.silence(0.05, sr=sr)) == []
    with pytest.raises(ValueError):
        dsp.detect_transients(clicks, sensitivity=1.5)


def test_chain_and_effect_wrappers():
    tone = _tone(hz=440.0, amp=0.4)
    original = tone.data.copy()
    effects = [
        dsp.Gain(-2.0),
        dsp.HighPass(80),
        dsp.LowPass(5000),
        dsp.BandPass(100, 4000),
        dsp.Notch(1000),
        dsp.Compressor(threshold_db=-20.0, ratio=2.0),
        dsp.Limiter(ceiling_db=-1.0),
        dsp.Gate(threshold_db=-60.0),
        dsp.Reverb(wet=0.1, seed=2),
        dsp.Delay(time_s=0.05, feedback=0.2, mix=0.1),
        dsp.Chorus(depth=0.3, rate_hz=0.5, mix=0.1),
        dsp.Saturator(drive_db=3.0),
    ]
    chained = dsp.Chain(effects).process(tone)
    manual = tone
    for effect in effects:
        manual = effect.process(manual)
    assert np.allclose(chained.data, manual.data)
    assert chained.frames == tone.frames and chained.sample_rate == tone.sample_rate
    assert np.array_equal(tone.data, original)

    empty = dsp.Chain().process(tone)
    assert np.allclose(empty.data, tone.data) and empty.data is not tone.data
    via_callable = dsp.Chain([lambda b: b.with_gain(-6.0)]).process(tone)
    assert via_callable.peak == pytest.approx(tone.peak * 10 ** (-6 / 20), rel=1e-3)
    assert np.allclose(dsp.Gain(-6.0)(tone).data, via_callable.data)
    with pytest.raises(ValueError):
        dsp.Chain([object()])
    with pytest.raises(ValueError):
        dsp.Chain(["not an effect"])
    with pytest.raises(ValueError):
        dsp.Gain(float("nan")).process(tone)
