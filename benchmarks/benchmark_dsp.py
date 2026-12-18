"""Small reproducible benchmark for core buffer operations and DSP (not a test)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from toikhoi_kit.audio import AudioBuffer
from toikhoi_kit.dsp import Chain, Compressor, HighPass, Reverb, compress
from toikhoi_kit.mastering import analyze_master


def _timed(label: str, fn, runs: int = 3, audio_seconds: float | None = None) -> None:
    best = float("inf")
    result = None
    for _ in range(runs):
        start = time.perf_counter()
        result = fn()
        best = min(best, time.perf_counter() - start)
    line = f"{label:<28} {best * 1000:8.1f} ms"
    if audio_seconds is not None and best > 0:
        line += f"  ({audio_seconds / best:7.1f}x realtime)"
    print(line)
    return result


def main() -> None:
    seconds = 10.0
    sr = 48_000
    t = np.arange(round(seconds * sr), dtype=np.float32) / sr
    data = np.vstack([0.4 * np.sin(2 * np.pi * 220 * t), 0.4 * np.sin(2 * np.pi * 330 * t)])
    buf = AudioBuffer(data, sr)

    _timed(
        "noise + RMS",
        lambda: AudioBuffer.noise(seconds, sr=sr, channels=2, seed=1).rms_db,
        audio_seconds=seconds,
    )
    _timed("normalize", lambda: buf.normalize(-3.0), audio_seconds=seconds)
    _timed("resample 48k->44.1k", lambda: buf.resample(44_100), audio_seconds=seconds)
    _timed(
        "compress",
        lambda: compress(buf, threshold_db=-18, ratio=3),
        audio_seconds=seconds,
    )
    _timed(
        "chain hp+comp+reverb",
        lambda: Chain(
            [HighPass(80), Compressor(threshold_db=-18, ratio=3), Reverb(wet=0.12)]
        ).process(buf),
        audio_seconds=seconds,
    )
    _timed("master QC report", lambda: analyze_master(buf), audio_seconds=seconds)

    out = Path("out/benchmark_dsp.wav")
    buf.save(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
