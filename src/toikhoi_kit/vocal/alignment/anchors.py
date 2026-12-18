"""Vocal anchor extraction, confidence scoring and protected regions."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from .config import AlignmentConfig

ANCHOR_IMPORTANCES: dict[str, float] = {
    "phrase_start": 1.0,
    "stressed_syllable": 0.95,
    "note_attack": 0.85,
    "word_start": 0.75,
    "weak_syllable": 0.4,
    "breath": 0.0,
    "vibrato_peak": 0.0,
}
IMPORTANCE_BY_KIND = ANCHOR_IMPORTANCES

LYRIC_WORD_CONFIDENCE_CAP = 0.8


@dataclass(frozen=True)
class VocalAnchor:
    """A vocal onset candidate with its timeline position and musical importance."""

    id: str
    source_time_sec: float
    timeline_time_sec: float
    confidence: float
    importance: float
    kind: str
    phrase_id: int | None = None
    pitch_hz: float | None = None
    energy_db: float | None = None
    protected: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source_time_sec": _round_num(self.source_time_sec, 6),
            "timeline_time_sec": _round_num(self.timeline_time_sec, 6),
            "confidence": _round_num(self.confidence),
            "importance": _round_num(self.importance),
            "kind": self.kind,
            "phrase_id": self.phrase_id,
            "pitch_hz": _round_num(self.pitch_hz, 3),
            "energy_db": _round_num(self.energy_db, 3),
            "protected": bool(self.protected),
        }


def _round_num(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _unit(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return float(np.clip(number, 0.0, 1.0))


def calculate_confidence(
    flux: float,
    energy: float,
    pitch_change: float,
    voiced_probability: float,
    breath_probability: float = 0.0,
) -> float:
    """Combine normalized onset features and voice/breath likelihoods."""
    f = _unit(flux)
    e = _unit(energy)
    p = _unit(pitch_change)
    v = _unit(voiced_probability)
    b = _unit(breath_probability)
    score = (0.35 * f + 0.25 * e + 0.25 * p + 0.15 * v) * (1.0 - 0.8 * b)
    return float(np.clip(score, 0.0, 1.0))


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _onset_fields(onset: Any) -> tuple[float, float, float, float, float]:
    if isinstance(onset, (int, float, np.floating, np.integer)):
        return float(onset), 0.5, 0.0, 0.0, 0.0
    if isinstance(onset, (tuple, list)) and onset and isinstance(onset[0], (int, float)):
        time = float(onset[0])
        confidence = float(onset[1]) if len(onset) > 1 else 0.5
        return time, confidence, 0.0, 0.0, 0.0
    time = float(_field(onset, "time", _field(onset, "time_sec", 0.0)))
    confidence = float(_field(onset, "confidence", 0.5))
    flux = float(_field(onset, "spectral_flux", _field(onset, "flux", 0.0)))
    energy = float(_field(onset, "energy_rise", _field(onset, "energy", 0.0)))
    pitch = float(_field(onset, "pitch_change", 0.0))
    return time, confidence, flux, energy, pitch


def _parse_phrases(phrases: Sequence[Any] | None) -> list[tuple[float, float]]:
    if not phrases:
        return []
    parsed: list[tuple[float, float]] = []
    for item in phrases:
        if isinstance(item, Mapping):
            start = item.get("start", item.get("start_sec", item.get("start_seconds")))
            end = item.get("end", item.get("end_sec", item.get("end_seconds")))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            start, end = item[0], item[1]
        else:
            start = getattr(item, "start", getattr(item, "start_sec", None))
            end = getattr(item, "end", getattr(item, "end_sec", None))
        if start is None or end is None:
            continue
        start_f, end_f = float(start), float(end)
        if end_f < start_f:
            start_f, end_f = end_f, start_f
        parsed.append((start_f, end_f))
    return parsed


def _nearest_time_index(times: np.ndarray, value: float) -> int:
    return int(np.argmin(np.abs(times - value)))


def _classify_details(
    onset: Any,
    features: Any = None,
    phrases: Sequence[Any] | None = None,
    *,
    word_times: Sequence[float] | None = None,
    phrase_start_tolerance_sec: float = 0.12,
    word_tolerance_sec: float = 0.08,
    stress_confidence: float = 0.72,
    breath_probability: float | None = None,
    confidence: float | None = None,
) -> tuple[str, int | None]:
    time, conf, flux, energy, pitch = _onset_fields(onset)
    if confidence is not None:
        conf = float(confidence)

    phrases_parsed = _parse_phrases(phrases)
    phrase_id: int | None = None
    for idx, (start, end) in enumerate(phrases_parsed):
        if start - 1e-9 <= time <= end + 1e-9:
            phrase_id = idx
            break

    if breath_probability is not None and _unit(breath_probability) >= 0.5:
        return "breath", phrase_id
    if features is not None:
        times = np.asarray(getattr(features, "times", []), dtype=np.float64).ravel()
        flatness = np.asarray(getattr(features, "flatness", []), dtype=np.float64).ravel()
        voiced = np.asarray(getattr(features, "voiced", []), dtype=bool).ravel()
        if times.size and flatness.size == times.size:
            idx = _nearest_time_index(times, time)
            if (
                flatness[idx] >= 0.55
                and (voiced.size != times.size or not bool(voiced[idx]))
                and pitch < 0.1
            ):
                return "breath", phrase_id

    for idx, (start, _end) in enumerate(phrases_parsed):
        if abs(time - start) <= phrase_start_tolerance_sec:
            return "phrase_start", idx

    if word_times:
        for word_time in word_times:
            if abs(time - float(word_time)) <= word_tolerance_sec:
                return "word_start", phrase_id

    if conf < 0.35:
        return "weak_syllable", phrase_id
    if conf >= stress_confidence and (energy >= 0.45 or flux >= 0.40 or conf >= 0.82):
        return "stressed_syllable", phrase_id
    if pitch >= 0.30 or (flux >= 0.55 and energy >= 0.35 and conf >= 0.50):
        return "note_attack", phrase_id
    return "weak_syllable", phrase_id


def classify_anchor(
    onset: Any,
    features: Any = None,
    phrases: Sequence[Any] | None = None,
    *,
    confidence: float | None = None,
    breath_probability: float | None = None,
    word_times: Sequence[float] | None = None,
) -> str:
    """Return an anchor kind for one onset (phrase_start, stressed_syllable, ...)."""
    kind, _phrase_id = _classify_details(
        onset,
        features,
        phrases,
        word_times=word_times,
        confidence=confidence,
        breath_probability=breath_probability,
    )
    return kind


def merge_duplicate_anchors(
    anchors: Sequence[VocalAnchor], min_distance_ms: float
) -> list[VocalAnchor]:
    """Merge anchors closer than ``min_distance_ms``, keeping higher importance/confidence."""
    if not math.isfinite(min_distance_ms) or min_distance_ms < 0.0:
        raise ValueError("min_distance_ms must be non-negative")
    if not anchors:
        return []
    ordered = sorted(
        anchors,
        key=lambda a: (float(a.source_time_sec), a.id),
    )
    min_distance = float(min_distance_ms) / 1000.0
    merged: list[VocalAnchor] = []
    cluster: list[VocalAnchor] = [ordered[0]]
    cluster_start = float(ordered[0].source_time_sec)

    def flush(group: list[VocalAnchor]) -> None:
        if not group:
            return
        best = max(
            group,
            key=lambda a: (float(a.importance), float(a.confidence), -float(a.source_time_sec)),
        )
        merged.append(best)

    for anchor in ordered[1:]:
        if float(anchor.source_time_sec) - cluster_start <= min_distance + 1e-12:
            cluster.append(anchor)
        else:
            flush(cluster)
            cluster = [anchor]
            cluster_start = float(anchor.source_time_sec)
    flush(cluster)
    return merged


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    arr = np.asarray(mask, dtype=bool).ravel()
    runs: list[tuple[int, int]] = []
    i = 0
    n = int(arr.size)
    while i < n:
        if not arr[i]:
            i += 1
            continue
        j = i + 1
        while j < n and arr[j]:
            j += 1
        runs.append((i, j))
        i = j
    return runs


def _mask_regions(
    times: np.ndarray, mask: np.ndarray, min_duration: float, reason: str
) -> list[tuple[float, float, str]]:
    arr = np.asarray(times, dtype=np.float64).ravel()
    mask_arr = np.asarray(mask, dtype=bool).ravel()
    if arr.size == 0 or mask_arr.size != arr.size:
        return []
    regions: list[tuple[float, float, str]] = []
    for i, j in _runs(mask_arr):
        start = float(arr[i])
        end = float(arr[j - 1])
        if end < start:
            start, end = end, start
        if end - start >= min_duration - 1e-12 or (start == end and min_duration <= 0.0):
            regions.append((start, end, reason))
    return regions


def _first_present(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _first_attr(obj: Any, *keys: str) -> Any:
    for key in keys:
        value = getattr(obj, key, None)
        if value is not None:
            return value
    return None


def _parse_curve(curve: Any, *value_keys: str) -> tuple[np.ndarray, np.ndarray, Any] | None:
    if curve is None:
        return None
    voiced: Any = None
    if isinstance(curve, Mapping):
        times_raw = _first_present(curve, "time", "times")
        values_raw = _first_present(curve, *value_keys)
        voiced = curve.get("voiced")
    elif isinstance(curve, (tuple, list)) and len(curve) == 2:
        times_raw, values_raw = curve
        voiced = None
    else:
        times_raw = _first_attr(curve, "time", "times")
        values_raw = _first_attr(curve, *value_keys)
        voiced = getattr(curve, "voiced", None)

    if values_raw is None:
        if voiced is None:
            return None
        voiced_arr = np.asarray(voiced, dtype=bool).ravel()
        values = np.full(voiced_arr.size, np.nan, dtype=np.float64)
        if times_raw is None:
            times = np.arange(voiced_arr.size, dtype=np.float64) * 0.01
        else:
            times = np.asarray(times_raw, dtype=np.float64).ravel()
        if times.size != voiced_arr.size:
            n = min(times.size, voiced_arr.size)
            times = times[:n]
            voiced_arr = voiced_arr[:n]
        return times, values, voiced_arr
    values = np.asarray(values_raw, dtype=np.float64).ravel()
    if times_raw is None:
        times = np.arange(values.size, dtype=np.float64) * 0.01
    else:
        times = np.asarray(times_raw, dtype=np.float64).ravel()
    if times.size != values.size:
        n = min(times.size, values.size)
        times = times[:n]
        values = values[:n]
    if voiced is not None:
        voiced_arr = np.asarray(voiced, dtype=bool).ravel()
        if voiced_arr.size != values.size:
            voiced_arr = np.resize(voiced_arr, values.size)
        voiced = voiced_arr
    return times, values, voiced


def _semitone_values(values: np.ndarray) -> np.ndarray:
    out = np.asarray(values, dtype=np.float64).copy()
    finite = np.isfinite(out)
    if (
        finite.any()
        and float(np.nanmax(out[finite])) <= 128.0
        and float(np.nanmin(out[finite])) >= 0.0
    ):
        # Values look like MIDI note numbers (pitch contour.midi).
        return out
    with np.errstate(divide="ignore", invalid="ignore"):
        midi = 12.0 * np.log2(np.where(finite & (out > 0.0), out, np.nan))
    return midi


def _aligned_mask(times_src: np.ndarray, mask_src: np.ndarray, times_dst: np.ndarray) -> np.ndarray:
    if mask_src.size == 0:
        return np.zeros(times_dst.size, dtype=bool)
    if (
        times_src.size == mask_src.size
        and times_src.size == times_dst.size
        and np.allclose(times_src, times_dst)
    ):
        return np.asarray(mask_src, dtype=bool)
    indices = np.searchsorted(times_src, times_dst, side="left")
    indices = np.clip(indices, 0, times_src.size - 1)
    return np.asarray(mask_src, dtype=bool)[indices]


def detect_protected_regions(
    pitch_contour: Any,
    energy_curve: Any,
    phrases: Sequence[Any] | None = None,
    *,
    silence_floor_db: float = -40.0,
    silence_relative_db: float = 30.0,
    min_silence_sec: float = 0.08,
    min_sustained_sec: float = 0.25,
    min_vibrato_sec: float = 0.2,
    min_unvoiced_sec: float = 0.08,
    vibrato_min_semitones: float = 0.20,
    vibrato_max_semitones: float = 2.50,
) -> list[tuple[float, float, str]]:
    """Heuristically locate regions that should not be snapped to the grid.

    Returns ``(start_sec, end_sec, reason)`` tuples for silence, sustained notes,
    vibrato, breath-like gaps and low-confidence unvoiced active regions.
    """
    regions: list[tuple[float, float, str]] = []
    phrases_parsed = _parse_phrases(phrases)

    energy_parts = _parse_curve(energy_curve, "rms_db", "energy_db", "rms")
    times_e: np.ndarray | None = None
    active_mask: np.ndarray | None = None
    if energy_parts is not None:
        times_e, db_e, _ = energy_parts
        finite_db = db_e[np.isfinite(db_e)]
        if finite_db.size:
            max_db = float(np.max(finite_db))
            threshold = max(silence_floor_db, max_db - silence_relative_db)
            silent_mask = np.isfinite(db_e) & (db_e < threshold)
            regions.extend(_mask_regions(times_e, silent_mask, min_silence_sec, "silence"))
            active_mask = np.isfinite(db_e) & ~silent_mask

    pitch_parts = _parse_curve(pitch_contour, "hz", "pitch_hz", "midi")
    times_p: np.ndarray | None = None
    voiced_mask: np.ndarray | None = None
    if pitch_parts is not None:
        times_p, pitch_values, voiced_raw = pitch_parts
        if voiced_raw is not None:
            voiced_mask = np.asarray(voiced_raw, dtype=bool).ravel()
            if voiced_mask.size != times_p.size:
                voiced_mask = np.resize(voiced_mask, times_p.size)
        else:
            voiced_mask = np.isfinite(pitch_values) & (pitch_values > 0.0)
        semitones = _semitone_values(pitch_values)
        for i, j in _runs(voiced_mask):
            duration = (
                float(times_p[j]) - float(times_p[i])
                if j < times_p.size
                else float(times_p[j - 1]) - float(times_p[i])
            )
            if duration < min_sustained_sec:
                continue
            segment = semitones[i:j]
            finite = segment[np.isfinite(segment)]
            if finite.size < 3:
                continue
            pitch_range = float(np.max(finite) - np.min(finite))
            diffs = np.diff(finite)
            signs = np.sign(diffs[np.abs(diffs) > 0.02])
            changes = int(np.sum(signs[1:] != signs[:-1])) if signs.size > 1 else 0
            end = float(times_p[j - 1])
            if (
                duration >= min_vibrato_sec
                and vibrato_min_semitones <= pitch_range <= vibrato_max_semitones
                and changes >= 2
            ):
                regions.append((float(times_p[i]), end, "vibrato"))
            elif pitch_range <= 1.50:
                regions.append((float(times_p[i]), end, "sustained_note"))

    if (
        times_p is not None
        and voiced_mask is not None
        and times_e is not None
        and active_mask is not None
    ):
        active_at_pitch = _aligned_mask(times_e, active_mask, times_p)
        unvoiced_active = active_at_pitch & ~voiced_mask
        for region in _mask_regions(times_p, unvoiced_active, min_unvoiced_sec, "low_confidence"):
            start, end, _reason = region
            covered = any(
                start < phrase_end and end > phrase_start
                for phrase_start, phrase_end in phrases_parsed
            )
            reason = "low_confidence" if covered or not phrases_parsed else "breath"
            regions.append((start, end, reason))

    regions.sort(key=lambda item: (item[0], item[1], item[2]))
    return regions


def filter_protected_anchors(
    anchors: Sequence[VocalAnchor],
    protected_regions: Sequence[Any],
) -> list[VocalAnchor]:
    """Return a new list with ``protected=True`` on anchors inside protected regions."""
    intervals: list[tuple[float, float]] = []
    for region in protected_regions:
        if isinstance(region, Mapping):
            start = region.get("start", region.get("start_sec"))
            end = region.get("end", region.get("end_sec"))
        elif isinstance(region, (tuple, list)) and len(region) >= 2:
            start, end = region[0], region[1]
        else:
            start = getattr(region, "start", getattr(region, "start_sec", None))
            end = getattr(region, "end", getattr(region, "end_sec", None))
        if start is None or end is None:
            continue
        start_f, end_f = float(start), float(end)
        if end_f < start_f:
            start_f, end_f = end_f, start_f
        intervals.append((start_f, end_f))

    result: list[VocalAnchor] = []
    for anchor in anchors:
        t = float(anchor.source_time_sec)
        is_protected = any(start - 1e-9 <= t <= end + 1e-9 for start, end in intervals)
        result.append(replace(anchor, protected=True) if is_protected else anchor)
    return result


def _features_from_source(
    audio: Any,
    *,
    sr: int,
    hop_length: int,
) -> tuple[Any, np.ndarray | None]:
    from .features import VocalFeatures, extract_features

    if isinstance(audio, VocalFeatures):
        return audio, None

    if isinstance(audio, Mapping):
        hop_seconds = float(audio.get("hop_seconds", hop_length / sr))
        onset_score_raw = audio.get("onset_score")
        times_raw = audio.get("times", audio.get("time"))
        if onset_score_raw is None:
            onset_score_raw = np.zeros(0, dtype=np.float64)
        onset_score = np.asarray(onset_score_raw, dtype=np.float64).ravel()
        if times_raw is None:
            times = np.arange(onset_score.size, dtype=np.float64) * hop_seconds
        else:
            times = np.asarray(times_raw, dtype=np.float64).ravel()
        n = times.size

        def arr(name: str, default: float = 0.0, dtype: Any = np.float64) -> np.ndarray:
            raw = audio.get(name)
            if raw is None:
                return np.full(n, default, dtype=dtype)
            values = np.asarray(raw, dtype=dtype).ravel()
            if values.size == n:
                return values
            if values.size == 0:
                return np.full(n, default, dtype=dtype)
            return np.resize(values, n).astype(dtype, copy=False)

        features = VocalFeatures(
            times=times,
            spectral_flux=arr("spectral_flux"),
            energy_rise=arr("energy_rise"),
            pitch_change=arr("pitch_change"),
            onset_score=arr("onset_score"),
            rms=arr("rms", 1.0),
            flatness=arr("flatness"),
            voiced=arr("voiced", 0.0, bool),
            hop_seconds=hop_seconds,
        )
        pitch_raw = _first_present(audio, "hz", "pitch_hz")
        pitch_hz = None if pitch_raw is None else np.asarray(pitch_raw, dtype=np.float64).ravel()
        return features, pitch_hz

    if isinstance(audio, tuple) and len(audio) == 2 and not isinstance(audio[0], (str, Path)):
        y = np.asarray(audio[0], dtype=np.float32).ravel()
        actual_sr = int(audio[1])
        return extract_features(y, actual_sr, hop_length=hop_length), None

    if isinstance(audio, np.ndarray):
        y = np.asarray(audio, dtype=np.float32)
        if y.ndim > 1:
            y = np.mean(y, axis=0)
        return extract_features(y.ravel(), sr, hop_length=hop_length), None

    from ...core import AudioBuffer

    if isinstance(audio, AudioBuffer):
        buf = audio.to_mono()
        if buf.sample_rate != sr:
            buf = buf.resample(sr)
        y = np.asarray(buf.data[0], dtype=np.float32)
        return extract_features(y, sr, hop_length=hop_length), None

    import librosa

    y_loaded, _ = librosa.load(str(audio), sr=sr, mono=True)
    y = np.asarray(y_loaded, dtype=np.float32)
    return extract_features(y, sr, hop_length=hop_length), None


def _phrases_from_features(features: Any) -> list[tuple[float, float]]:
    rms = np.asarray(features.rms, dtype=np.float64).ravel()
    times = np.asarray(features.times, dtype=np.float64).ravel()
    if rms.size == 0 or times.size != rms.size:
        return []
    peak = float(np.max(rms))
    if peak <= 1e-9:
        return []
    active = rms >= max(1e-6, 0.02 * peak)
    hop = float(getattr(features, "hop_seconds", 0.0))
    if hop <= 0.0 and times.size > 1:
        hop = float(np.median(np.diff(times)))
    hop = hop if hop > 0.0 else 0.005
    max_gap_frames = max(0, round(0.25 / hop))
    runs: list[tuple[int, int]] = []
    for i, j in _runs(active):
        if runs and i - runs[-1][1] <= max_gap_frames:
            runs[-1] = (runs[-1][0], j)
        else:
            runs.append((i, j))
    phrases: list[tuple[float, float]] = []
    n = times.size
    for i, j in runs:
        start = float(times[i])
        end = float(times[j]) if j < n else float(times[j - 1] + hop)
        if end - start >= 0.05 - 1e-12:
            phrases.append((start, end))
    return phrases


def _word_fields(item: Any, index: int) -> tuple[str, float, float | None, float] | None:
    if isinstance(item, Mapping):
        text = str(item.get("word", item.get("text", f"word-{index}")))
        start = _first_present(item, "start", "start_sec", "start_seconds")
        if start is None and item.get("start_ms") is not None:
            start = float(item["start_ms"]) / 1000.0
        end = _first_present(item, "end", "end_sec", "end_seconds")
        if end is None and item.get("end_ms") is not None:
            end = float(item["end_ms"]) / 1000.0
        confidence_raw = item.get("confidence")
    else:
        text = str(getattr(item, "word", getattr(item, "text", f"word-{index}")))
        start = _first_attr(item, "start", "start_sec", "start_seconds")
        if start is None and getattr(item, "start_ms", None) is not None:
            start = float(item.start_ms) / 1000.0
        end = _first_attr(item, "end", "end_sec", "end_seconds")
        if end is None and getattr(item, "end_ms", None) is not None:
            end = float(item.end_ms) / 1000.0
        confidence_raw = getattr(item, "confidence", None)
    if start is None:
        return None
    start_f = float(start)
    if not math.isfinite(start_f) or start_f < 0.0:
        return None
    end_f: float | None = None
    if end is not None:
        candidate_end = float(end)
        if math.isfinite(candidate_end):
            end_f = candidate_end
    base_conf = 0.85 if confidence_raw is None else _unit(confidence_raw, 0.85)
    return text, start_f, end_f, base_conf


def _iter_lyrics_words(lyrics: Any) -> list[Any]:
    if lyrics is None:
        return []
    if isinstance(lyrics, Mapping):
        if "words" in lyrics and isinstance(lyrics["words"], Sequence):
            return list(lyrics["words"])
        if "lines" in lyrics and isinstance(lyrics["lines"], Sequence):
            words: list[Any] = []
            for line in lyrics["lines"]:
                if isinstance(line, Mapping):
                    words.extend(line.get("words", []) or [])
                else:
                    words.extend(getattr(line, "words", ()) or ())
            return words
        return []
    if hasattr(lyrics, "lines") and not isinstance(lyrics, Sequence):
        words = []
        for line in getattr(lyrics, "lines", ()) or ():
            if isinstance(line, Mapping):
                words.extend(line.get("words", []) or [])
            else:
                words.extend(getattr(line, "words", ()) or ())
        return words
    if isinstance(lyrics, Sequence) and not isinstance(lyrics, (str, bytes)):
        return list(lyrics)
    return []


def _nearest_energy_db(features: Any, time: float) -> float | None:
    times = np.asarray(features.times, dtype=np.float64).ravel()
    rms = np.asarray(features.rms, dtype=np.float64).ravel()
    if times.size == 0 or rms.size != times.size:
        return None
    idx = _nearest_time_index(times, time)
    value = float(rms[idx])
    if not math.isfinite(value):
        return None
    return float(20.0 * np.log10(max(value, 1e-10)))


def _nearest_pitch_hz(pitch_hz: np.ndarray | None, features: Any, time: float) -> float | None:
    if pitch_hz is None or pitch_hz.size == 0:
        return None
    times = np.asarray(features.times, dtype=np.float64).ravel()
    idx = _nearest_time_index(times, time) if times.size else 0
    if idx >= pitch_hz.size:
        return None
    value = float(pitch_hz[idx])
    if not math.isfinite(value) or value <= 0.0:
        return None
    return value


def extract_vocal_anchors(
    audio: Any,
    config: AlignmentConfig | None = None,
    lyrics: Sequence[Any] | None = None,
    timeline_offset_sec: float = 0.0,
    *,
    sr: int = 24000,
    hop_length: int = 120,
    onset_threshold: float = 0.12,
) -> list[VocalAnchor]:
    """Extract deterministic vocal anchors from audio, features or feature arrays.

    ``source_time_sec`` is relative to the audio; ``timeline_time_sec`` adds
    ``timeline_offset_sec``. Lyrics word starts are added as capped-confidence
    ``word_start`` anchors.
    """
    cfg = config or AlignmentConfig()
    if sr <= 0:
        raise ValueError("sr must be positive")
    if hop_length <= 0:
        raise ValueError("hop_length must be positive")
    if not math.isfinite(timeline_offset_sec):
        raise ValueError("timeline_offset_sec must be finite")

    features, pitch_hz = _features_from_source(audio, sr=sr, hop_length=hop_length)
    from .onset import detect_onsets_from_features

    onsets = detect_onsets_from_features(features, threshold=onset_threshold)
    phrases = _phrases_from_features(features)
    times = np.asarray(features.times, dtype=np.float64).ravel()
    voiced = np.asarray(features.voiced, dtype=bool).ravel()
    flatness = np.asarray(features.flatness, dtype=np.float64).ravel()
    hop = float(getattr(features, "hop_seconds", 0.0))
    if hop <= 0.0:
        hop = hop_length / float(sr)

    energy_curve = None
    if times.size and np.asarray(features.rms).size == times.size:
        rms = np.asarray(features.rms, dtype=np.float64)
        energy_curve = {
            "time": times,
            "rms_db": 20.0 * np.log10(np.maximum(rms, 1e-10)),
        }
    pitch_contour = None
    if times.size and (voiced.size == times.size or pitch_hz is not None):
        pitch_contour = {"time": times, "voiced": voiced}
        if pitch_hz is not None:
            pitch_contour["hz"] = pitch_hz
    protected_regions = detect_protected_regions(pitch_contour, energy_curve, phrases)
    if flatness.size == times.size and times.size:
        active = np.ones(times.size, dtype=bool)
        if energy_curve is not None:
            db = np.asarray(energy_curve["rms_db"], dtype=np.float64)
            finite_db = db[np.isfinite(db)]
            if finite_db.size:
                threshold = max(-40.0, float(np.max(finite_db)) - 30.0)
                active = np.isfinite(db) & (db >= threshold)
        breath_mask = active & (flatness >= 0.30)
        protected_regions.extend(_mask_regions(times, breath_mask, 0.12, "breath"))
        protected_regions.sort(key=lambda item: (item[0], item[1], item[2]))

    onset_anchors: list[VocalAnchor] = []
    n_voiced = voiced.size
    for index, onset in enumerate(onsets):
        time = float(onset.time)
        kind, phrase_id = _classify_details(onset, features=features, phrases=phrases)
        if phrase_id is None:
            for idx, (start, end) in enumerate(phrases):
                if start - 1e-9 <= time <= end + 1e-9:
                    phrase_id = idx
                    break
        voiced_probability = 0.0
        breath_probability = 0.0
        if times.size and n_voiced == times.size:
            frame = _nearest_time_index(times, time)
            window = max(1, round(0.03 / hop)) if hop > 0 else 1
            lo = max(0, frame - window)
            hi = min(times.size, frame + window + 1)
            voiced_probability = float(np.mean(voiced[lo:hi])) if hi > lo else 0.0
            if flatness.size == times.size:
                breath_probability = _unit(flatness[frame])
        confidence = calculate_confidence(
            onset.spectral_flux,
            onset.energy_rise,
            onset.pitch_change,
            voiced_probability,
            breath_probability,
        )
        onset_anchors.append(
            VocalAnchor(
                id=f"onset-{index:04d}",
                source_time_sec=time,
                timeline_time_sec=time + float(timeline_offset_sec),
                confidence=confidence,
                importance=ANCHOR_IMPORTANCES.get(kind, 0.4),
                kind=kind,
                phrase_id=phrase_id,
                pitch_hz=_nearest_pitch_hz(pitch_hz, features, time),
                energy_db=_nearest_energy_db(features, time),
                protected=False,
            )
        )

    onset_anchors = merge_duplicate_anchors(onset_anchors, cfg.min_anchor_distance_ms)

    word_anchors: list[VocalAnchor] = []
    for index, item in enumerate(_iter_lyrics_words(lyrics)):
        parsed = _word_fields(item, index)
        if parsed is None:
            continue
        _text, start, _end, base_conf = parsed
        confidence = min(LYRIC_WORD_CONFIDENCE_CAP, _unit(base_conf, 0.85))
        phrase_id = None
        for idx, (p_start, p_end) in enumerate(phrases):
            if p_start - 1e-9 <= start <= p_end + 1e-9:
                phrase_id = idx
                break
        word_anchors.append(
            VocalAnchor(
                id=f"word-{index:04d}",
                source_time_sec=start,
                timeline_time_sec=start + float(timeline_offset_sec),
                confidence=float(confidence),
                importance=ANCHOR_IMPORTANCES["word_start"],
                kind="word_start",
                phrase_id=phrase_id,
                pitch_hz=None,
                energy_db=_nearest_energy_db(features, start) if times.size else None,
                protected=False,
            )
        )

    anchors = sorted(
        [*onset_anchors, *word_anchors],
        key=lambda a: (float(a.source_time_sec), a.id),
    )
    return filter_protected_anchors(anchors, protected_regions)


__all__ = [
    "ANCHOR_IMPORTANCES",
    "IMPORTANCE_BY_KIND",
    "LYRIC_WORD_CONFIDENCE_CAP",
    "VocalAnchor",
    "calculate_confidence",
    "classify_anchor",
    "detect_protected_regions",
    "extract_vocal_anchors",
    "filter_protected_anchors",
    "merge_duplicate_anchors",
]
