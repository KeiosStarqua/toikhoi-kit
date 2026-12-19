"""Microphone benchmark: noise, SNR, spectrum, dynamics, clipping and report artifacts."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer

DEFAULT_MIC_TIMELINE: dict[str, tuple[float, float]] = {
    "silence": (0.0, 15.0),
    "speaking": (15.0, 30.0),
    "sustained": (30.0, 45.0),
    "dynamic": (45.0, 60.0),
    "sibilance_plosive": (60.0, 75.0),
    "real_vocal": (75.0, 120.0),
}
_OPTIONAL_SEGMENTS = ("transient", "post_silence")
_VOCAL_SEGMENTS = ("speaking", "sustained", "dynamic", "real_vocal")
_BANDS = {
    "sub_20_60": (20.0, 60.0),
    "bass_60_250": (60.0, 250.0),
    "low_mid_250_1k": (250.0, 1000.0),
    "mid_1k_3k": (1000.0, 3000.0),
    "presence_3k_6k": (3000.0, 6000.0),
    "sibilance_6k_10k": (6000.0, 10000.0),
    "air_10k_20k": (10000.0, 20000.0),
}
MIC_SCORE_WEIGHTS: dict[str, float] = {
    "snr_cleanliness": 0.25,
    "naturalness": 0.25,
    "dynamic_range": 0.15,
    "spectral_detail": 0.15,
    "distortion_clipping": 0.10,
    "sibilance_plosive": 0.10,
}
CLIP_LEVEL = 0.999
_SILENCE_FLOOR_DB = 1e-12


@dataclass
class _Prepared:
    labels: list[str]
    reference: str
    sample_rate: int
    raw: dict[str, AudioBuffer]
    mono: dict[str, np.ndarray]
    shifts: dict[str, float]
    source_rates: dict[str, int]
    timeline: dict[str, tuple[float, float]]


def _r(value: float | None, digits: int = 2) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _db(amplitude: float) -> float:
    return float(20.0 * np.log10(max(float(amplitude), _SILENCE_FLOOR_DB)))


def _power_db(power: float) -> float:
    return float(10.0 * np.log10(max(float(power), 1e-24)))


def _normalize_timeline(
    timeline: Mapping[str, Sequence[float]] | None,
) -> dict[str, tuple[float, float]]:
    out = dict(DEFAULT_MIC_TIMELINE)
    if timeline is None:
        return out
    if not isinstance(timeline, Mapping):
        raise TypeError("timeline must be a mapping of segment name to [start, end] seconds")
    for key, span in timeline.items():
        if key not in DEFAULT_MIC_TIMELINE and key not in _OPTIONAL_SEGMENTS:
            raise ValueError(f"unknown timeline segment: {key}")
        if not isinstance(span, Sequence) or isinstance(span, (str, bytes)) or len(span) != 2:
            raise ValueError(f"timeline segment {key!r} must be [start, end] seconds")
        start, end = float(span[0]), float(span[1])
        if not np.isfinite(start) or not np.isfinite(end) or start < 0.0 or end <= start:
            raise ValueError(f"timeline segment {key!r} must satisfy 0 <= start < end")
        out[key] = (start, end)
    return out


def _slice(y: np.ndarray, sr: int, span: tuple[float, float]) -> np.ndarray:
    a = max(0, min(len(y), round(span[0] * sr)))
    b = max(a, min(len(y), round(span[1] * sr)))
    return y[a:b]


def _frame_db(y: np.ndarray, sr: int, *, win_s: float = 0.05, hop_s: float = 0.025) -> np.ndarray:
    """Frame RMS levels in dBFS for a 1D signal."""
    win = max(1, round(win_s * sr))
    hop = max(1, round(hop_s * sr))
    if len(y) < win:
        return np.empty(0, dtype=np.float64)
    sq = y.astype(np.float64) ** 2
    cum = np.concatenate([[0.0], np.cumsum(sq)])
    starts = np.arange(0, len(y) - win + 1, hop)
    powers = (cum[starts + win] - cum[starts]) / win
    return 10.0 * np.log10(np.maximum(powers, 1e-24))


def _shift(y: np.ndarray, samples: int) -> np.ndarray:
    """Shift a 1D signal in time, keeping its length (positive = delay)."""
    if samples == 0:
        return y
    out = np.zeros_like(y)
    if samples > 0:
        if samples < len(y):
            out[samples:] = y[:-samples]
    else:
        if -samples < len(y):
            out[:samples] = y[-samples:]
    return out


def _estimate_shift_seconds(reference: np.ndarray, other: np.ndarray, sr: int) -> float:
    """Envelope cross-correlation lag to add to ``other`` so it lines up with ``reference``."""
    from scipy.signal import correlate, correlation_lags

    hop = max(1, round(0.01 * sr))
    n = min(len(reference), len(other)) // hop
    if n < 2:
        return 0.0
    er = np.sqrt(np.mean(reference[: n * hop].reshape(n, hop) ** 2, axis=1))
    eo = np.sqrt(np.mean(other[: n * hop].reshape(n, hop) ** 2, axis=1))
    er = er - er.mean()
    eo = eo - eo.mean()
    norm = np.sqrt(np.sum(er**2) * np.sum(eo**2))
    if norm <= 1e-12:
        return 0.0
    corr = correlate(er, eo, mode="full", method="fft")
    lags = correlation_lags(len(er), len(eo), mode="full")
    return float(lags[int(np.argmax(corr))] * hop / sr)


def _prepare(
    recordings: Mapping[str, AudioBuffer],
    timeline: Mapping[str, Sequence[float]] | None,
) -> _Prepared:
    if not isinstance(recordings, Mapping) or not recordings:
        raise ValueError("recordings must be a non-empty mapping of label -> AudioBuffer")
    labels = list(recordings.keys())
    if any(not isinstance(label, str) or not label.strip() for label in labels):
        raise ValueError("recording labels must be non-empty strings")
    buffers: dict[str, AudioBuffer] = {}
    for label, value in recordings.items():
        buf = ensure_buffer(value)
        if buf.frames == 0:
            raise ValueError(f"recording {label!r} has no audio frames")
        buffers[label] = buf
    target_sr = max(buf.sample_rate for buf in buffers.values())
    resampled = {
        label: buf if buf.sample_rate == target_sr else buf.resample(target_sr)
        for label, buf in buffers.items()
    }
    raw_mono = {label: buf.to_mono().data[0].astype(np.float64) for label, buf in resampled.items()}
    reference = labels[0]
    shifts: dict[str, float] = {}
    aligned: dict[str, np.ndarray] = {reference: raw_mono[reference]}
    for label in labels[1:]:
        shift = _estimate_shift_seconds(raw_mono[reference], raw_mono[label], target_sr)
        shifts[label] = shift
        aligned[label] = _shift(raw_mono[label], round(shift * target_sr))
    shifts[reference] = 0.0
    return _Prepared(
        labels=labels,
        reference=reference,
        sample_rate=target_sr,
        raw=resampled,
        mono=aligned,
        shifts=shifts,
        source_rates={label: int(buf.sample_rate) for label, buf in buffers.items()},
        timeline=_normalize_timeline(timeline),
    )


def _noise_metrics(
    y: np.ndarray, sr: int, timeline: dict[str, tuple[float, float]]
) -> tuple[float, float, int]:
    levels = _frame_db(_slice(y, sr, timeline["silence"]), sr)
    if levels.size == 0:
        return -120.0, 0.0, 0
    # Median power rejects the sync clap / stray transient inside the silence window.
    noise_db = float(np.median(levels))
    quiet = levels[levels <= noise_db + 6.0]
    noise_db = _power_db(float(np.mean(10.0 ** (quiet / 10.0)))) if quiet.size else noise_db
    modulation = float(np.std(quiet)) if quiet.size > 2 else 0.0
    return noise_db, modulation, int(quiet.size)


def _active_levels(
    y: np.ndarray, sr: int, span: tuple[float, float], noise_db: float
) -> np.ndarray:
    levels = _frame_db(_slice(y, sr, span), sr)
    return levels[levels > noise_db + 6.0]


def _snr_metrics(
    y: np.ndarray, sr: int, timeline: dict[str, tuple[float, float]], noise_db: float
) -> dict[str, Any]:
    segment_rms: dict[str, float | None] = {}
    powers: list[np.ndarray] = []
    for name in _VOCAL_SEGMENTS:
        levels = _active_levels(y, sr, timeline[name], noise_db)
        if levels.size:
            segment_rms[name] = _r(_power_db(float(np.mean(10.0 ** (levels / 10.0)))))
            powers.append(10.0 ** (levels / 10.0))
        else:
            segment_rms[name] = None
    if not powers:
        return {"snr_db": None, "active_rms_dbfs": None, "segment_rms_dbfs": segment_rms}
    mean_power = float(np.mean(np.concatenate(powers)))
    noise_power = 10.0 ** (noise_db / 10.0)
    return {
        "snr_db": _r(_power_db(mean_power / max(noise_power, 1e-30))),
        "active_rms_dbfs": _r(_power_db(mean_power)),
        "segment_rms_dbfs": segment_rms,
    }


def _band_energy(psd: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> float:
    mask = (freqs >= lo) & (freqs <= hi)
    if not np.any(mask):
        return 0.0
    return float(np.trapezoid(psd[mask], freqs[mask]))


def _vocal_signal(y: np.ndarray, sr: int, timeline: dict[str, tuple[float, float]]) -> np.ndarray:
    parts = [_slice(y, sr, timeline[name]) for name in _VOCAL_SEGMENTS]
    parts = [p for p in parts if len(p)]
    return np.concatenate(parts) if parts else np.empty(0, dtype=np.float64)


def _spectrum_profile(
    y: np.ndarray, sr: int, timeline: dict[str, tuple[float, float]]
) -> tuple[np.ndarray, np.ndarray]:
    from scipy.signal import welch

    vocal = _vocal_signal(y, sr, timeline)
    if len(vocal) < 256:
        return np.empty(0), np.empty(0)
    nperseg = min(4096, len(vocal))
    return welch(vocal, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)


def _spectral_metrics(
    y: np.ndarray, sr: int, timeline: dict[str, tuple[float, float]]
) -> dict[str, Any]:
    freqs, psd = _spectrum_profile(y, sr, timeline)
    if freqs.size == 0:
        return {
            "band_energy_pct": {k: None for k in _BANDS},
            "centroid_hz": None,
            "rolloff85_hz": None,
            "hf_energy_ratio_db": None,
        }
    nyq = min(20000.0, sr / 2.0)
    mask = (freqs >= 20.0) & (freqs <= nyq)
    f = freqs[mask]
    p = psd[mask]
    total = _band_energy(p, f, 20.0, nyq)
    if total <= 0.0:
        return {
            "band_energy_pct": {k: None for k in _BANDS},
            "centroid_hz": None,
            "rolloff85_hz": None,
            "hf_energy_ratio_db": None,
        }
    band_pct = {
        name: _r(100.0 * _band_energy(p, f, lo, hi) / total) for name, (lo, hi) in _BANDS.items()
    }
    centroid = float(np.sum(f * p) / max(np.sum(p), 1e-30))
    cumulative = np.cumsum(p) / np.sum(p)
    rolloff = float(f[min(int(np.searchsorted(cumulative, 0.85)), len(f) - 1)])
    hf = _band_energy(p, f, 6000.0, min(20000.0, sr / 2.0))
    return {
        "band_energy_pct": band_pct,
        "centroid_hz": _r(centroid),
        "rolloff85_hz": _r(rolloff),
        "hf_energy_ratio_db": _r(_power_db(hf / total)),
    }


def _dynamic_metrics(
    y: np.ndarray,
    sr: int,
    buf: AudioBuffer,
    timeline: dict[str, tuple[float, float]],
    noise_db: float,
) -> dict[str, Any]:
    levels = _active_levels(y, sr, timeline["dynamic"], noise_db)
    if levels.size >= 2:
        dynamic_span = float(np.percentile(levels, 95) - np.percentile(levels, 10))
    elif levels.size == 1:
        dynamic_span = 0.0
    else:
        dynamic_span = None
    peak_db = _db(float(np.max(np.abs(buf.data))))
    rms_db = _db(float(np.sqrt(np.mean(y.astype(np.float64) ** 2))))
    return {
        "dynamic_range_db": _r(dynamic_span),
        "crest_factor_db": _r(peak_db - rms_db),
        "peak_to_noise_db": _r(peak_db - noise_db),
        "sample_peak_dbfs": _r(peak_db),
        "rms_dbfs": _r(rms_db),
    }


def _clipping_metrics(buf: AudioBuffer) -> dict[str, Any]:
    absd = np.abs(buf.data)
    mask = absd >= CLIP_LEVEL
    sample_count = int(mask.sum())
    frame_mask = np.any(mask, axis=0)
    max_run = 0
    if frame_mask.any():
        edges = np.diff(np.concatenate(([False], frame_mask, [False])).astype(np.int8))
        starts = np.where(edges == 1)[0]
        ends = np.where(edges == -1)[0]
        max_run = int(np.max(ends - starts))
    clipped_frames = int(frame_mask.sum())
    return {
        "detected": bool(sample_count > 0),
        "sample_count": sample_count,
        "frame_ratio": _r(clipped_frames / max(buf.frames, 1), 6),
        "max_run_samples": max_run,
        "sample_peak_dbfs": _r(_db(float(absd.max()) if absd.size else 0.0)),
    }


def _transient_metrics(
    y: np.ndarray,
    sr: int,
    timeline: dict[str, tuple[float, float]],
    noise_db: float,
) -> dict[str, Any]:
    from scipy.ndimage import uniform_filter1d
    from scipy.signal import welch

    empty = {
        "found": False,
        "time_seconds": None,
        "rise_time_ms": None,
        "decay_time_ms": None,
        "peak_dbfs": None,
        "hf_energy_ratio_db": None,
    }
    span = timeline.get("transient", timeline["silence"])
    start_sample = max(0, round(span[0] * sr))
    segment = _slice(y, sr, span)
    if len(segment) < max(8, round(0.01 * sr)):
        return empty
    win = max(1, round(0.001 * sr))
    power = uniform_filter1d(segment.astype(np.float64) ** 2, size=win, mode="nearest")
    peak_idx = int(np.argmax(power))
    peak_power = float(power[peak_idx])
    if peak_power <= 0.0 or _power_db(peak_power) < noise_db + 12.0:
        return empty
    peak_amp = float(np.sqrt(peak_power))
    look = min(peak_idx, max(1, round(0.06 * sr)))
    before = power[peak_idx - look : peak_idx + 1]
    below10 = np.where(before < (0.1 * peak_amp) ** 2)[0]
    below90 = np.where(before < (0.9 * peak_amp) ** 2)[0]
    rise_ms = None
    if below10.size and below90.size:
        i10 = int(below10[-1])
        i90 = int(below90[-1])
        if i90 >= i10:
            rise_ms = (i90 - i10) / sr * 1000.0
    after = power[peak_idx : peak_idx + max(1, round(0.25 * sr))]
    below_decay = np.where(after < 0.01 * peak_power)[0]
    decay_ms = float(below_decay[0] / sr * 1000.0) if below_decay.size else None
    event = segment[peak_idx : peak_idx + max(1, round(0.03 * sr))]
    hf_ratio = None
    if len(event) >= 64:
        ef, ep = welch(event, fs=sr, nperseg=min(1024, len(event)))
        total = _band_energy(ep, ef, 0.0, sr / 2.0)
        hf = _band_energy(ep, ef, 2000.0, min(10000.0, sr / 2.0))
        if total > 0.0:
            hf_ratio = _r(_power_db(hf / total))
    return {
        "found": True,
        "time_seconds": _r((start_sample + peak_idx) / sr, 3),
        "rise_time_ms": _r(rise_ms),
        "decay_time_ms": _r(decay_ms),
        "peak_dbfs": _r(_db(peak_amp)),
        "hf_energy_ratio_db": hf_ratio,
    }


def _sibilance_plosive_metrics(
    y: np.ndarray, sr: int, timeline: dict[str, tuple[float, float]]
) -> dict[str, Any]:
    from scipy.signal import welch

    segment = _slice(y, sr, timeline["sibilance_plosive"])
    if len(segment) < 64:
        return {"sibilance_hf_ratio_db": None, "plosive_lf_ratio_db": None}
    nperseg = min(2048, len(segment))
    f, psd = welch(segment, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)
    total = _band_energy(psd, f, 20.0, min(20000.0, sr / 2.0))
    if total <= 0.0:
        return {"sibilance_hf_ratio_db": None, "plosive_lf_ratio_db": None}
    sib = _band_energy(psd, f, 5000.0, min(10000.0, sr / 2.0))
    plosive = _band_energy(psd, f, 20.0, 160.0)
    return {
        "sibilance_hf_ratio_db": _r(_power_db(sib / total)),
        "plosive_lf_ratio_db": _r(_power_db(plosive / total)),
    }


def _agc_metrics(
    y: np.ndarray,
    sr: int,
    timeline: dict[str, tuple[float, float]],
    noise_db: float,
    modulation_db: float,
) -> dict[str, Any]:
    post = timeline.get("post_silence")
    shift = None
    if post is not None:
        levels = _frame_db(_slice(y, sr, post), sr)
        if levels.size:
            post_db = float(np.median(levels))
            quiet = levels[levels <= post_db + 6.0]
            if quiet.size:
                post_db = _power_db(float(np.mean(10.0 ** (quiet / 10.0))))
            shift = post_db - noise_db
    suspected = bool((shift is not None and shift > 6.0) or modulation_db > 3.0)
    return {
        "suspected": suspected,
        "noise_modulation_db": _r(modulation_db),
        "post_loud_noise_shift_db": _r(shift),
        "note": "Heuristic only; verify AGC/auto-gain is disabled in the device settings.",
    }


def _stereo_metrics(buf: AudioBuffer) -> dict[str, Any]:
    if buf.channels < 2:
        return {"channel_count": buf.channels, "channel_correlation": None, "channel_rms_db": None}
    channels = buf.data[:2].astype(np.float64)
    rms = [_r(_db(float(np.sqrt(np.mean(ch**2))))) for ch in channels]
    corr = None
    if buf.channels == 2:
        std_l, std_r = float(np.std(channels[0])), float(np.std(channels[1]))
        if std_l > 0.0 and std_r > 0.0:
            corr = _r(float(np.corrcoef(channels[0], channels[1])[0, 1]))
    balance = None
    if rms[0] is not None and rms[1] is not None:
        balance = _r(abs(rms[0] - rms[1]))
    return {
        "channel_count": buf.channels,
        "channel_correlation": corr,
        "channel_rms_db": rms,
        "channel_balance_db": balance,
    }


def _scale(value: float | None, low: float, high: float) -> float | None:
    if value is None:
        return None
    return float(np.clip((value - low) / (high - low), 0.0, 1.0) * 100.0)


def _scores(device: dict[str, Any]) -> dict[str, Any]:
    noise = device["noise_floor_dbfs"]
    snr = device["snr_db"]
    dyn = device["dynamic_range_db"]
    freq = device["frequency"]
    sib = device["sibilance_plosive"]
    clipping = device["clipping"]

    snr_score = _scale(snr, 10.0, 40.0)
    noise_score = _scale(-noise, 40.0, 70.0) if noise is not None else None
    parts = [s for s in (snr_score, noise_score) if s is not None]
    cleanliness = (
        0.6 * snr_score + 0.4 * noise_score
        if snr_score is not None and noise_score is not None
        else (parts[0] if parts else None)
    )
    dynamic_score = _scale(dyn, 10.0, 30.0)
    detail_score = _scale(freq.get("hf_energy_ratio_db"), -30.0, -10.0)
    distortion_score = 0.0 if clipping.get("detected") else 100.0
    sib_score = _scale(
        None if sib.get("sibilance_hf_ratio_db") is None else -sib["sibilance_hf_ratio_db"],
        5.0,
        20.0,
    )
    plosive_score = _scale(
        None if sib.get("plosive_lf_ratio_db") is None else -sib["plosive_lf_ratio_db"],
        8.0,
        30.0,
    )
    sp_parts = [s for s in (sib_score, plosive_score) if s is not None]
    sp_score = float(np.mean(sp_parts)) if sp_parts else None

    component_scores: dict[str, float | None] = {
        "snr_cleanliness": cleanliness,
        "naturalness": None,
        "dynamic_range": dynamic_score,
        "spectral_detail": detail_score,
        "distortion_clipping": distortion_score,
        "sibilance_plosive": sp_score,
    }
    components: dict[str, Any] = {}
    weighted = 0.0
    weight_sum = 0.0
    for key, weight in MIC_SCORE_WEIGHTS.items():
        score = component_scores[key]
        item: dict[str, Any] = {
            "score": None if score is None else round(float(score), 1),
            "weight": weight,
        }
        if key == "naturalness":
            item["manual"] = True
            item["note"] = "Subjective: listen to the aligned recordings and score by ear."
        else:
            weighted += (score if score is not None else 0.0) * weight
            if score is not None:
                weight_sum += weight
        components[key] = item
    objective = round(weighted / weight_sum, 1) if weight_sum > 0.0 else None
    return {
        "objective_score": objective,
        "objective_weight": round(weight_sum, 2),
        "components": components,
    }


def _analyze_prepared(prepared: _Prepared) -> dict[str, Any]:
    devices: dict[str, Any] = {}
    timeline = prepared.timeline
    sr = prepared.sample_rate
    for label in prepared.labels:
        y = prepared.mono[label]
        buf = prepared.raw[label]
        noise_db, modulation, _ = _noise_metrics(y, sr, timeline)
        snr = _snr_metrics(y, sr, timeline, noise_db)
        spectral = _spectral_metrics(y, sr, timeline)
        dynamic = _dynamic_metrics(y, sr, buf, timeline, noise_db)
        device = {
            "sample_rate": sr,
            "source_sample_rate": prepared.source_rates[label],
            "channels": buf.channels,
            "alignment_shift_seconds": _r(prepared.shifts[label], 4),
            "noise_floor_dbfs": _r(noise_db),
            "noise_modulation_db": _r(modulation),
            **snr,
            "frequency": spectral,
            **dynamic,
            "clipping": _clipping_metrics(buf),
            "thd": {
                "measured": False,
                "db": None,
                "note": "True THD requires a calibrated reference tone/source; not measurable from a voice take.",
            },
            "transient": _transient_metrics(y, sr, timeline, noise_db),
            "sibilance_plosive": _sibilance_plosive_metrics(y, sr, timeline),
            "agc": _agc_metrics(y, sr, timeline, noise_db, modulation),
            "stereo": _stereo_metrics(buf),
        }
        device["scores"] = _scores(device)
        devices[label] = device
    notes = [
        "Frequency response is a relative vocal spectrum balance, not a calibrated sweep-response measurement.",
        "THD is not measured; a calibrated reference source is required.",
        "Naturalness is subjective and intentionally left unscored; listen before deciding.",
        "Scores are heuristic weights for vocal-production comparison, not an international standard.",
        "All metrics use the mono mixdown; clipping is checked on every original channel.",
    ]
    warnings: list[str] = []
    for label, device in devices.items():
        if device["clipping"]["detected"]:
            warnings.append(f"{label}: clipping detected")
        if device["agc"].get("suspected"):
            warnings.append(f"{label}: AGC heuristic triggered")
    return {
        "schema_version": "1.0",
        "reference": prepared.reference,
        "sample_rate": sr,
        "timeline": {k: [v[0], v[1]] for k, v in timeline.items()},
        "weights": dict(MIC_SCORE_WEIGHTS),
        "devices": devices,
        "notes": notes,
        "warnings": warnings,
    }


def analyze_mic_benchmark(
    recordings: Mapping[str, AudioBuffer],
    *,
    timeline: Mapping[str, Sequence[float]] | None = None,
) -> dict[str, Any]:
    """Compare microphone recordings captured simultaneously on the same script."""
    return _analyze_prepared(_prepare(recordings, timeline))


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------
def _plot_waveform(prepared: _Prepared, result: dict[str, Any], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = prepared.labels
    fig, axes = plt.subplots(
        len(labels), 1, figsize=(14, 2.2 * len(labels) + 0.6), sharex=True, squeeze=False
    )
    sr = prepared.sample_rate
    timeline = result["timeline"]
    colors = ["#6aa9ff", "#ffb86c", "#8be9a8", "#ff7b91", "#c792ea"]
    for idx, label in enumerate(labels):
        ax = axes[idx, 0]
        y = prepared.mono[label]
        win = max(1, round(0.01 * sr))
        n = len(y) // win
        if n > 0:
            block = y[: n * win].reshape(n, win)
            t = (np.arange(n) * win + win / 2) / sr
            ax.fill_between(
                t,
                block.min(axis=1),
                block.max(axis=1),
                linewidth=0,
                color=colors[idx % len(colors)],
            )
        ax.set_ylim(-1.0, 1.0)
        ax.set_ylabel(label, rotation=0, ha="right", va="center", fontsize=9)
        ax.grid(True, axis="x", alpha=0.25)
        ax.tick_params(axis="y", labelsize=8)
    for key, span in timeline.items():
        for ax in axes[:, 0]:
            ax.axvline(span[0], color="#888", lw=0.6, ls="--", alpha=0.6)
            ax.axvline(span[1], color="#888", lw=0.6, ls="--", alpha=0.6)
    top = axes[0, 0]
    for key, span in timeline.items():
        top.text(
            (span[0] + span[1]) / 2,
            1.03,
            key,
            transform=top.get_xaxis_transform(),
            ha="center",
            va="bottom",
            fontsize=7,
            rotation=20,
        )
    axes[-1, 0].set_xlabel("Time (s)")
    fig.suptitle("Waveform (10 ms min/max envelope, aligned)", y=0.99)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def _plot_spectrum(prepared: _Prepared, result: dict[str, Any], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 4.5))
    sr = prepared.sample_rate
    colors = ["#6aa9ff", "#ffb86c", "#8be9a8", "#ff7b91", "#c792ea"]
    for idx, label in enumerate(prepared.labels):
        freqs, psd = _spectrum_profile(
            prepared.mono[label],
            sr,
            {k: (v[0], v[1]) for k, v in result["timeline"].items()},
        )
        if freqs.size == 0:
            continue
        total = _band_energy(psd, freqs, 20.0, min(20000.0, sr / 2.0))
        if total <= 0.0:
            continue
        mask = (freqs >= 20.0) & (freqs <= min(20000.0, sr / 2.0))
        ax.semilogx(
            freqs[mask],
            10.0 * np.log10(psd[mask] / total + 1e-24),
            label=label,
            color=colors[idx % len(colors)],
            lw=1.4,
        )
    ax.set_xlim(20, min(20000, sr / 2))
    ax.set_xlabel("Frequency (Hz)")
    ax.set_ylabel("Normalized PSD (dB)")
    ax.set_title("Relative vocal spectrum (vocal segments combined)")
    ax.grid(True, which="both", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def _plot_spectrogram(prepared: _Prepared, result: dict[str, Any], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy.signal import spectrogram

    labels = prepared.labels
    sr = prepared.sample_rate
    fig, axes = plt.subplots(
        len(labels), 1, figsize=(14, 2.3 * len(labels) + 0.5), sharex=True, squeeze=False
    )
    for idx, label in enumerate(labels):
        ax = axes[idx, 0]
        y = prepared.mono[label]
        nperseg = min(2048, max(256, len(y) // 8))
        step = max(nperseg // 2, round(0.04 * sr))
        freqs, times, sxx = spectrogram(
            y, fs=sr, nperseg=nperseg, noverlap=max(0, nperseg - step), mode="magnitude"
        )
        db = 20.0 * np.log10(np.maximum(sxx, 1e-12))
        keep = freqs <= min(12000.0, sr / 2.0)
        vmax = float(np.percentile(db[keep], 99.5)) if np.any(keep) else 0.0
        ax.pcolormesh(
            times,
            freqs[keep],
            db[keep],
            shading="auto",
            cmap="magma",
            vmin=vmax - 80.0,
            vmax=vmax,
            rasterized=True,
        )
        ax.set_ylabel(label, rotation=0, ha="right", va="center", fontsize=9)
        ax.tick_params(axis="y", labelsize=8)
    axes[-1, 0].set_xlabel("Time (s)")
    fig.suptitle("Spectrogram (0–12 kHz)", y=0.99)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def _plot_levels(result: dict[str, Any], path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = list(result["devices"])
    devices = result["devices"]
    metrics = [
        ("noise_floor_dbfs", "Noise floor (dBFS)", "lower is better"),
        ("snr_db", "SNR (dB)", "higher is better"),
        ("dynamic_range_db", "Dynamic range (dB)", "higher is better"),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.6))
    colors = ["#6aa9ff", "#ffb86c", "#8be9a8", "#ff7b91", "#c792ea"]
    for ax, (key, title, hint) in zip(axes, metrics):
        values = [devices[label].get(key) or 0.0 for label in labels]
        bars = ax.bar(
            range(len(labels)), values, color=[colors[i % len(colors)] for i in range(len(labels))]
        )
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=20, ha="right", fontsize=8)
        ax.set_title(f"{title}\n({hint})", fontsize=9)
        ax.grid(True, axis="y", alpha=0.25)
        for bar, value in zip(bars, values):
            va = "bottom" if value >= 0 else "top"
            offset = 0.5 if value >= 0 else -0.5
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                value + offset,
                f"{value:.1f}",
                ha="center",
                va=va,
                fontsize=8,
            )
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def _fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{float(value):.{digits}f}"
    return str(value)


def _render_html(result: dict[str, Any]) -> str:
    import html

    labels = list(result["devices"])
    devices = result["devices"]

    def esc(value: Any) -> str:
        return html.escape(str(value))

    def table_rows(rows: list[tuple[str, str, Any]]) -> str:
        out = []
        for title, note, getter in rows:
            cells = "".join(f"<td>{esc(getter(devices[label]))}</td>" for label in labels)
            out.append(f"<tr><th>{esc(title)}<small>{esc(note)}</small></th>{cells}</tr>")
        return "\n".join(out)

    score_headers = "".join(f"<th>{esc(label)}</th>" for label in labels)
    score_rows = []
    for key, weight in result["weights"].items():
        cells = []
        for label in labels:
            item = devices[label]["scores"]["components"][key]
            value = "listen" if item.get("manual") else _fmt(item.get("score"), 1)
            cells.append(f"<td>{esc(value)}</td>")
        score_rows.append(
            f"<tr><th>{esc(key)} <small>({weight:.0%})</small></th>{''.join(cells)}</tr>"
        )
    objective_cells = "".join(
        f"<td><strong>{esc(_fmt(devices[label]['scores']['objective_score'], 1))}</strong></td>"
        for label in labels
    )
    score_rows.append(
        f"<tr><th>objective score <small>(excl. naturalness)</small></th>{objective_cells}</tr>"
    )

    metric_rows = [
        ("Noise floor (dBFS)", "lower is better", lambda d: _fmt(d.get("noise_floor_dbfs"))),
        (
            "Noise modulation (dB)",
            "lower is steadier",
            lambda d: _fmt(d.get("noise_modulation_db")),
        ),
        ("SNR (dB)", "higher is better", lambda d: _fmt(d.get("snr_db"))),
        ("Dynamic range (dB)", "higher is better", lambda d: _fmt(d.get("dynamic_range_db"))),
        ("Crest factor (dB)", "peak − RMS", lambda d: _fmt(d.get("crest_factor_db"))),
        ("Peak (dBFS)", "headroom", lambda d: _fmt(d.get("sample_peak_dbfs"))),
        ("RMS (dBFS)", "raw capture level", lambda d: _fmt(d.get("rms_dbfs"))),
        ("Peak to noise (dB)", "usable span", lambda d: _fmt(d.get("peak_to_noise_db"))),
        ("Clipping", "none desired", lambda d: _fmt(d["clipping"].get("detected"))),
        ("Clipped samples", "count", lambda d: _fmt(d["clipping"].get("sample_count"), 0)),
        ("Centroid (Hz)", "brightness", lambda d: _fmt(d["frequency"].get("centroid_hz"), 1)),
        (
            "HF > 6 kHz (dB)",
            "detail / air",
            lambda d: _fmt(d["frequency"].get("hf_energy_ratio_db")),
        ),
        (
            "Sibilance 5–10 kHz ratio (dB)",
            "lower = softer",
            lambda d: _fmt(d["sibilance_plosive"].get("sibilance_hf_ratio_db")),
        ),
        (
            "Plosive 20–160 Hz ratio (dB)",
            "lower = less boom",
            lambda d: _fmt(d["sibilance_plosive"].get("plosive_lf_ratio_db")),
        ),
        (
            "Transient rise (ms)",
            "lower = faster",
            lambda d: _fmt(d["transient"].get("rise_time_ms")),
        ),
        ("Transient peak (dBFS)", "", lambda d: _fmt(d["transient"].get("peak_dbfs"))),
        ("THD", "not measured (needs reference)", lambda d: "—"),
        ("AGC suspected", "heuristic", lambda d: _fmt(d["agc"].get("suspected"))),
        (
            "Stereo channel corr.",
            "if stereo",
            lambda d: _fmt(d["stereo"].get("channel_correlation")),
        ),
        (
            "Alignment shift (s)",
            "to reference",
            lambda d: _fmt(d.get("alignment_shift_seconds"), 3),
        ),
    ]
    metric_rows_html = table_rows(metric_rows)

    band_keys = list(next(iter(devices.values()))["frequency"]["band_energy_pct"])
    band_rows = "\n".join(
        f"<tr><th>{esc(key)}</th>"
        + "".join(
            f"<td>{esc(_fmt(devices[label]['frequency']['band_energy_pct'].get(key)))}%</td>"
            for label in labels
        )
        + "</tr>"
        for key in band_keys
    )

    timeline_rows = "\n".join(
        f"<tr><td>{esc(key)}</td><td>{_fmt(span[0], 2)} – {_fmt(span[1], 2)} s</td></tr>"
        for key, span in result["timeline"].items()
    )
    notes = "".join(f"<li>{esc(note)}</li>" for note in result.get("notes", []))
    warnings = "".join(f"<li>{esc(w)}</li>" for w in result.get("warnings", []))
    warning_block = (
        f'<div class="warn"><strong>Warnings</strong><ul>{warnings}</ul></div>' if warnings else ""
    )
    images = "".join(
        f'<figure><img src="plots/{name}" alt="{name}"><figcaption>{name}</figcaption></figure>'
        for name in ("waveform.png", "spectrum.png", "spectrogram.png", "noise_snr.png")
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Microphone Benchmark — Vocal Capture</title>
<style>
  :root {{ color-scheme: dark; --bg:#12151c; --panel:#1c212c; --ink:#e7ebf3; --muted:#9aa4b5; --line:#303746; --accent:#6aa9ff; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 28px; font: 14px/1.5 system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--ink); }}
  main {{ max-width: 1180px; margin: 0 auto; }}
  h1 {{ margin: 0 0 6px; font-size: 26px; letter-spacing: -0.02em; }}
  h2 {{ margin: 28px 0 10px; font-size: 17px; }}
  .sub {{ color: var(--muted); margin: 0 0 18px; }}
  .warn {{ background: #3a2a12; border: 1px solid #7a5a1f; border-radius: 10px; padding: 12px 16px; margin: 14px 0; }}
  .note {{ background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px 16px; }}
  table {{ width: 100%; border-collapse: collapse; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--line); text-align: right; vertical-align: top; }}
  th:first-child, td:first-child {{ text-align: left; }}
  thead th {{ background: #252b38; color: var(--accent); }}
  tbody th {{ font-weight: 600; }}
  small {{ display: block; color: var(--muted); font-weight: 400; }}
  figure {{ margin: 14px 0; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px; }}
  figure img {{ width: 100%; height: auto; display: block; }}
  figcaption {{ color: var(--muted); font-size: 12px; margin-top: 6px; }}
  ul {{ margin: 6px 0; padding-left: 20px; }}
  code {{ background: #252b38; padding: 1px 5px; border-radius: 4px; }}
</style>
</head>
<body>
<main>
  <h1>Microphone Benchmark — Vocal Capture</h1>
  <p class="sub">Reference recording: <code>{esc(result["reference"])}</code> · sample rate: <code>{esc(result["sample_rate"])}</code> Hz · recordings aligned before analysis.</p>
  {warning_block}
  <h2>Vocal score (heuristic)</h2>
  <table><thead><tr><th>Component</th>{score_headers}</tr></thead><tbody>
  {"".join(score_rows)}
  </tbody></table>
  <p class="sub">Naturalness is intentionally left for listening; objective score renormalizes over the scored weights.</p>
  <h2>Metrics</h2>
  <table><thead><tr><th>Metric</th>{score_headers}</tr></thead><tbody>
  {metric_rows_html}
  </tbody></table>
  <h2>Spectrum band energy (% of vocal energy, 20 Hz–20 kHz)</h2>
  <table><thead><tr><th>Band</th>{score_headers}</tr></thead><tbody>
  {band_rows}
  </tbody></table>
  <h2>Plots</h2>
  {images}
  <h2>Timeline</h2>
  <table><thead><tr><th>Segment</th><th>Window</th></tr></thead><tbody>{timeline_rows}</tbody></table>
  <h2>Notes &amp; limits</h2>
  <div class="note"><ul>{notes}</ul></div>
</main>
</body>
</html>
"""


def write_mic_benchmark_report(
    recordings: Mapping[str, AudioBuffer],
    out_dir: str | Path,
    *,
    timeline: Mapping[str, Sequence[float]] | None = None,
) -> dict[str, Any]:
    """Run the benchmark and write ``metrics.json``, ``comparison.html`` and PNG plots."""
    prepared = _prepare(recordings, timeline)
    result = _analyze_prepared(prepared)
    out = Path(out_dir)
    plots = out / "plots"
    plots.mkdir(parents=True, exist_ok=True)
    _plot_waveform(prepared, result, plots / "waveform.png")
    _plot_spectrum(prepared, result, plots / "spectrum.png")
    _plot_spectrogram(prepared, result, plots / "spectrogram.png")
    _plot_levels(result, plots / "noise_snr.png")
    metrics_path = out / "metrics.json"
    html_path = out / "comparison.html"
    artifacts = {
        "metrics": str(metrics_path),
        "html": str(html_path),
        "waveform": str(plots / "waveform.png"),
        "spectrum": str(plots / "spectrum.png"),
        "spectrogram": str(plots / "spectrogram.png"),
        "levels": str(plots / "noise_snr.png"),
    }
    result["artifacts"] = artifacts
    metrics_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    html_path.write_text(_render_html(result), encoding="utf-8")
    return result
