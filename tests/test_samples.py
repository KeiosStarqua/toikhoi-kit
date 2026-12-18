"""Samples tests: ingest, analysis, chop, transforms, validation, registry."""

import json

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer, SampleMetadata
from toikhoi_kit.samples import Sample, SampleRegistry


def _tone(freq=220.0, seconds=1.0, sr=8000, peak=0.5):
    t = np.arange(round(seconds * sr), dtype=np.float32) / sr
    return AudioBuffer(peak * np.sin(2 * np.pi * freq * t), sr)


def _click_track(seconds=1.0, sr=8000, every=0.25):
    buf = AudioBuffer(np.zeros(round(seconds * sr), dtype=np.float32), sr)
    n = round(0.01 * sr)
    click = np.random.default_rng(0).standard_normal(n).astype(np.float32) * 0.5
    for i, start in enumerate(range(0, buf.frames, round(every * sr))):
        end = min(buf.frames, start + n)
        buf.data[0, start:end] += click[: end - start]
    return buf


def test_ingest_and_from_buffer(tmp_path):
    sr = 8000
    path = tmp_path / "My Loop.wav"
    _tone(seconds=1.0, sr=sr).save(path)
    sample = Sample.ingest(path, instrument="keys", style="lofi", tags=["warm", "chords"])
    assert sample.path == path
    assert sample.metadata.instrument == "keys"
    assert sample.metadata.style == "lofi"
    assert sample.metadata.tags == ["warm", "chords"]
    assert sample.metadata.source == "import"
    assert sample.metadata.sample_rate == sr
    assert sample.metadata.duration == pytest.approx(1.0)
    assert sample.metadata.id.startswith("my_loop_")
    assert sample.buffer.sample_rate == sr
    assert sample.to_metadata() is sample.metadata

    from_buf = Sample.from_buffer(_tone(220, 0.5, sr), SampleMetadata(id="manual", sample_rate=sr))
    assert from_buf.path is None
    assert from_buf.buffer.frames == 4000


def test_analysis_detects_features_and_caches():
    sr = 8000
    click_sample = Sample.from_buffer(
        _click_track(1.0, sr, every=0.125), SampleMetadata(id="clicks", sample_rate=sr)
    )
    transients = click_sample.detect_transients()
    assert isinstance(transients, list) and len(transients) >= 3
    assert all(t >= 0.0 for t in transients)
    assert click_sample.detect_transients(1.0) != []
    with pytest.raises(ValueError):
        click_sample.detect_transients(1.5)
    assert click_sample.classify_instruments() == ["drums"]

    bass = Sample.from_buffer(_tone(60.0, 0.7, sr), SampleMetadata(id="bass", sample_rate=sr))
    assert bass.classify_instruments() == ["bass"]
    bpm = bass.detect_bpm()
    assert isinstance(bpm, float) and bpm >= 0.0
    key = bass.detect_key()
    assert isinstance(key, str) and (key == "unknown" or key.endswith(("major", "minor")))

    result = bass.analyze()
    assert set(result) == {
        "duration",
        "sample_rate",
        "channels",
        "peak_db",
        "rms_db",
        "bpm",
        "key",
        "transients",
        "estimated_instrument",
    }
    assert result["duration"] == pytest.approx(0.7)
    assert result["channels"] == 1
    assert bass.metadata.analysis["duration"] == pytest.approx(0.7)
    assert bass._analysis == result


def test_chop_bars_equal_and_transients(tmp_path):
    sr = 8000
    path = tmp_path / "drumloop.wav"
    # 4 s at 120 bpm: one 4/4 bar = 2 s => exactly two clips.
    _click_track(4.0, sr).save(path)
    sample = Sample.ingest(path, instrument="drums", style="pop", tags=["loop"])
    clips = sample.chop(mode="bars", bars=1, target_bpm=120.0)
    assert len(clips) == 2
    assert all(c.buffer.frames == 2 * sr for c in clips)
    assert [c.metadata.id for c in clips] == ["drumloop_01", "drumloop_02"]
    for clip in clips:
        assert clip.buffer.sample_rate == sr
        assert clip.metadata.bpm == 120.0
        assert clip.metadata.bars == 1.0
        assert clip.metadata.instrument == "drums"
        assert clip.metadata.style == "pop"
        assert clip.metadata.tags == ["loop"]
        assert clip.metadata.duration == pytest.approx(2.0)
        assert clip.path is None

    # Remainder shorter than a full window is dropped; offset is honored.
    remainder = sample.chop(mode="bars", bars=1, target_bpm=120.0, offset_s=1.0)
    assert len(remainder) == 1
    assert remainder[0].buffer.frames == 2 * sr
    assert sample.chop(mode="bars", bars=2, target_bpm=120.0, offset_s=1.0) == []
    with pytest.raises(ValueError):
        sample.chop(mode="bars", bars=0)
    with pytest.raises(ValueError):
        sample.chop(mode="bars", target_bpm=0)
    with pytest.raises(ValueError):
        sample.chop(mode="bars", offset_s=-1)

    equal = sample.chop(mode="equal", count=4)
    assert len(equal) == 4
    assert all(c.buffer.frames == sr for c in equal)
    assert [c.metadata.id for c in equal] == [f"drumloop_{i:02d}" for i in range(1, 5)]
    with pytest.raises(ValueError):
        sample.chop(mode="equal", count=0)
    with pytest.raises(ValueError):
        sample.chop(mode="equal", count=10**9)

    transient_clips = sample.chop(mode="transients", min_length_s=0.2)
    assert len(transient_clips) >= 2
    assert sum(c.buffer.frames for c in transient_clips) == sample.buffer.frames
    with pytest.raises(ValueError):
        sample.chop(mode="bogus")


def test_transforms_and_validation():
    sr = 8000
    dc = AudioBuffer(np.full((1, 800), 0.25, dtype=np.float32), sr)
    sample = Sample.from_buffer(dc, SampleMetadata(id="dc", sample_rate=sr))
    cleaned = sample.remove_dc_offset()
    assert cleaned is not sample
    assert np.allclose(cleaned.buffer.data, 0.0)
    assert np.allclose(sample.buffer.data, 0.25)

    tone = Sample.from_buffer(
        _tone(220, 0.5, sr, peak=0.5), SampleMetadata(id="tone", sample_rate=sr)
    )
    assert tone.validate() == []
    faded = tone.apply_edge_fades(10.0)
    assert abs(faded.buffer.data[0, 0]) < 1e-6
    assert abs(faded.buffer.data[0, -1]) < 1e-6
    assert faded.validate() == []

    clipping = Sample.from_buffer(
        AudioBuffer(np.ones((1, 1000), dtype=np.float32), sr),
        SampleMetadata(id="clip", sample_rate=sr),
    )
    assert any("clipping" in issue for issue in clipping.validate())
    silence = Sample.from_buffer(
        AudioBuffer(np.zeros((1, 1000), dtype=np.float32), sr),
        SampleMetadata(id="silence", sample_rate=sr),
    )
    assert any("silence" in issue for issue in silence.validate())
    short = Sample.from_buffer(_tone(220, 0.01, sr), SampleMetadata(id="short", sample_rate=sr))
    assert any("short" in issue for issue in short.validate())
    mismatch = Sample.from_buffer(
        _tone(220, 0.5, sr), SampleMetadata(id="mismatch", sample_rate=44100)
    )
    assert any("sample rate" in issue for issue in mismatch.validate())
    with pytest.raises(ValueError):
        tone.apply_edge_fades(-1)


def test_registry_persist_reload_and_search(tmp_path):
    path = tmp_path / "registry.json"
    reg = SampleRegistry(path)
    assert len(reg) == 0

    s1 = Sample.from_buffer(
        _tone(220, 0.2, 8000),
        SampleMetadata(
            id="keys_1",
            instrument="Electric Keys",
            style="Bedroom Pop",
            bpm=108.0,
            key="C major",
            tags=["warm", "chords"],
            source="import",
            mood="bright",  # extra field preserved
        ),
    )
    s1.path = tmp_path / "keys_1.wav"
    s1.metadata.path = None
    md1 = reg.register(s1)
    assert md1.path == str(tmp_path / "keys_1.wav")
    assert reg.get("keys_1").mood == "bright"
    assert "keys_1" in reg and len(reg) == 1
    assert reg.get("missing") is None

    s2 = Sample.from_buffer(
        _tone(80, 0.2, 8000),
        SampleMetadata(
            id="bass_1",
            instrument="Synth Bass",
            style="Minimal Rnb",
            bpm=108.4,
            key="A minor",
            tags=["sub", "warm"],
        ),
    )
    reg.register(s2)
    with pytest.raises(ValueError):
        reg.register(s2)
    s2_meta = s2.metadata.model_copy(update={"style": "Minimal Rnb 2"})
    overwritten = reg.register(Sample.from_buffer(s2.buffer, s2_meta), overwrite=True)
    assert overwritten.style == "Minimal Rnb 2"
    assert len(reg) == 2

    # Search criteria
    assert [m.id for m in reg.search(instrument="keys")] == ["keys_1"]
    assert [m.id for m in reg.search(instrument="BASS")] == ["bass_1"]
    assert [m.id for m in reg.search(style="bedroom")] == ["keys_1"]
    assert [m.id for m in reg.search(tags=["warm"])] == ["keys_1", "bass_1"]
    assert [m.id for m in reg.search(tags=["warm", "chords"])] == ["keys_1"]
    assert [m.id for m in reg.search(tags="sub")] == ["bass_1"]
    assert [m.id for m in reg.search(bpm=108.0, bpm_tolerance=0.5)] == ["keys_1", "bass_1"]
    assert [m.id for m in reg.search(bpm=108.0, bpm_tolerance=0.1)] == ["keys_1"]
    assert [m.id for m in reg.search(key="a minor")] == ["bass_1"]
    assert [m.id for m in reg.search(text="bright")] == ["keys_1"]
    assert [m.id for m in reg.search(text="warm")] == ["keys_1", "bass_1"]
    assert reg.search(instrument="keys", tags=["sub"]) == []

    # Reload from disk; extra metadata survives roundtrip.
    reloaded = SampleRegistry(path)
    assert [m.id for m in reloaded.all()] == ["keys_1", "bass_1"]
    assert reloaded.get("keys_1").mood == "bright"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list) and raw[0]["mood"] == "bright"
    assert not list(tmp_path.glob("*.tmp"))

    # In-memory registry save/load explicit path.
    mem = SampleRegistry()
    mem.register(s2)
    with pytest.raises(ValueError):
        mem.save()
    out = mem.save(tmp_path / "sub" / "mem.json")
    assert out.exists() and mem.path == out
    assert [m.id for m in SampleRegistry(out).all()] == ["bass_1"]

    corrupt = tmp_path / "bad.json"
    corrupt.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        SampleRegistry(corrupt)
