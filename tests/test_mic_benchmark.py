"""Microphone benchmark tests using synthetic simultaneous recordings."""

from __future__ import annotations

import json

import numpy as np
import pytest
from typer.testing import CliRunner

from toikhoi_kit import analysis
from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer

SR = 16_000
TIMELINE = {
    "silence": (0.0, 0.4),
    "transient": (0.4, 0.7),
    "speaking": (0.7, 1.1),
    "sustained": (1.1, 1.5),
    "dynamic": (1.5, 1.9),
    "sibilance_plosive": (1.9, 2.3),
    "real_vocal": (2.3, 2.7),
    "post_silence": (2.7, 3.2),
}


def _perf(sr: int = SR, seconds: float = 3.2) -> np.ndarray:
    n = round(sr * seconds)
    t = np.arange(n, dtype=np.float64) / sr
    out = np.zeros(n, dtype=np.float64)

    def add(span, sig):
        a, b = round(span[0] * sr), round(span[1] * sr)
        b = min(b, n)
        out[a:b] += sig[: b - a]

    def gate(span, amp, freq):
        a, b = round(span[0] * sr), round(span[1] * sr)
        tt = t[: b - a]
        env = np.minimum(1.0, tt * 80.0) * np.minimum(1.0, (len(tt) / sr - tt) * 80.0)
        return amp * np.sin(2 * np.pi * freq * tt) * np.maximum(env, 0.0)

    # sync clap: decaying 2 kHz burst
    tt = np.arange(round(0.05 * sr)) / sr
    add((0.5, 0.55), 0.7 * np.sin(2 * np.pi * 2000 * tt) * np.exp(-tt / 0.008))
    add((0.7, 0.9), gate((0.7, 0.9), 0.12, 220))
    add((0.95, 1.1), gate((0.95, 1.1), 0.10, 330))
    add((1.1, 1.5), gate((1.1, 1.5), 0.30, 220))
    a, b = round(1.5 * sr), round(1.9 * sr)
    ramp = np.linspace(0.02, 0.55, b - a)
    out[a:b] += ramp * np.sin(2 * np.pi * 220 * t[a:b])
    add((1.95, 2.1), 0.15 * np.sin(2 * np.pi * 7000 * t[: round(0.15 * sr)]))
    add((2.15, 2.25), 0.35 * np.sin(2 * np.pi * 80 * t[: round(0.1 * sr)]))
    for freq in (220, 440, 660):
        add((2.3, 2.7), 0.08 * np.sin(2 * np.pi * freq * t[: round(0.4 * sr)]))
    return out


def _noise(n: int, amp: float, seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(n) * amp


def _devices():
    perf = _perf()
    n = len(perf)
    clean = perf + _noise(n, 0.0003)
    delay = round(0.02 * SR)
    delayed = np.concatenate([np.zeros(delay), perf[: n - delay]]) + _noise(n, 0.015, seed=1)
    clipped = np.clip(perf * 2.2 + _noise(n, 0.0003, seed=2), -1.0, 1.0)
    return {
        "clean": AudioBuffer(clean.astype(np.float32), SR),
        "noisy": AudioBuffer(delayed.astype(np.float32), SR),
        "clipped": AudioBuffer(clipped.astype(np.float32), SR),
    }


def test_mic_benchmark_metrics_and_alignment():
    result = analysis.analyze_mic_benchmark(_devices(), timeline=TIMELINE)
    devices = result["devices"]
    assert set(devices) == {"clean", "noisy", "clipped"}
    assert result["reference"] == "clean"

    clean, noisy, clipped = devices["clean"], devices["noisy"], devices["clipped"]
    assert clean["noise_floor_dbfs"] < noisy["noise_floor_dbfs"] - 15.0
    assert clean["snr_db"] > noisy["snr_db"] + 15.0
    assert 0.0 < clean["dynamic_range_db"] < 60.0
    assert clean["frequency"]["hf_energy_ratio_db"] is not None
    assert clean["clipping"]["detected"] is False
    assert clipped["clipping"]["detected"] is True
    assert clipped["clipping"]["sample_count"] > 0
    assert clean["thd"]["measured"] is False
    assert clean["transient"]["found"] is True
    assert clean["transient"]["rise_time_ms"] is not None
    assert noisy["transient"]["found"] is True
    assert clean["sibilance_plosive"]["sibilance_hf_ratio_db"] is not None
    assert clean["sibilance_plosive"]["plosive_lf_ratio_db"] is not None
    assert noisy["alignment_shift_seconds"] == pytest.approx(-0.02, abs=0.015)
    assert noisy["agc"]["suspected"] is False
    assert clean["scores"]["objective_score"] is not None
    assert clean["scores"]["components"]["naturalness"]["score"] is None
    assert 0.0 <= clean["scores"]["objective_score"] <= 100.0
    assert clean["source_sample_rate"] == SR


def test_mic_benchmark_validation():
    with pytest.raises(ValueError):
        analysis.analyze_mic_benchmark({})
    devices = {"a": AudioBuffer.silence(0.5, sr=8000, channels=1)}
    with pytest.raises(ValueError):
        analysis.analyze_mic_benchmark(devices, timeline={"unknown": (0.0, 1.0)})
    with pytest.raises(ValueError):
        analysis.analyze_mic_benchmark(devices, timeline={"silence": (1.0, 0.5)})
    with pytest.raises(ValueError):
        analysis.analyze_mic_benchmark({"a": "not audio"})  # type: ignore[dict-item]


def test_mic_benchmark_report_files(tmp_path):
    out = tmp_path / "report"
    result = analysis.write_mic_benchmark_report(
        {"clean": _devices()["clean"], "noisy": _devices()["noisy"]},
        out,
        timeline=TIMELINE,
    )
    for key in ("metrics", "html", "waveform", "spectrum", "spectrogram", "levels"):
        path = out / result["artifacts"][key]
        assert path.is_file() and path.stat().st_size > 0
    payload = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert payload["schema_version"] == "1.0"
    assert "clean" in payload["devices"]
    html = (out / "comparison.html").read_text(encoding="utf-8")
    assert "Microphone Benchmark" in html and "clean" in html and "noisy" in html


def test_mic_benchmark_cli(tmp_path):
    devices = _devices()
    paths = {}
    for label in ("clean", "noisy"):
        paths[label] = tmp_path / f"{label}.wav"
        devices[label].save(paths[label])
    timeline_path = tmp_path / "timeline.json"
    timeline_path.write_text(json.dumps(TIMELINE), encoding="utf-8")
    out = tmp_path / "report"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "audio",
            "mic-benchmark",
            f"a={paths['clean']}",
            f"b={paths['noisy']}",
            "--out",
            str(out),
            "--timeline",
            str(timeline_path),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "audio mic-benchmark"
    assert set(envelope["data"]["devices"]) == {"a", "b"}
    assert (out / "comparison.html").is_file()
    assert (out / "metrics.json").is_file()
