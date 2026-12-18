"""Sample wrapper: ingest, analysis, chopping and validation."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from hashlib import sha1
from pathlib import Path
from typing import Any

import numpy as np

from ..core import AudioBuffer, SampleMetadata

_KEY_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
_MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float64,
)
_MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float64,
)


_ANALYSIS_ERRORS = (ValueError, TypeError, RuntimeError, ZeroDivisionError, IndexError)


def _import_librosa():
    try:
        import librosa
    except ImportError:  # pragma: no cover
        return None
    return librosa


def _slug(text: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return value or "sample"


def _mono_float(sample: Sample) -> tuple[np.ndarray, int]:
    return sample.buffer.to_mono().data[0].astype(np.float32), sample.buffer.sample_rate


def _update_audio_fields(metadata: SampleMetadata, buf: AudioBuffer) -> None:
    metadata.sample_rate = buf.sample_rate
    metadata.duration = round(buf.duration, 6)


def _strip_analysis(metadata: SampleMetadata) -> None:
    extra = getattr(metadata, "__pydantic_extra__", None)
    if isinstance(extra, dict):
        extra.pop("analysis", None)


@dataclass
class Sample:
    """An audio buffer with metadata and optional source file path."""

    buffer: AudioBuffer
    metadata: SampleMetadata
    path: Path | None = None
    _analysis: dict[str, Any] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.path is not None:
            self.path = Path(self.path)
        elif self.metadata.path:
            self.path = Path(self.metadata.path)

    @classmethod
    def ingest(
        cls,
        path: str | Path,
        *,
        instrument: str | None = None,
        style: str | None = None,
        tags: list[str] | None = None,
        source: str = "import",
    ) -> Sample:
        """Load an audio file into a new Sample with filename-derived id."""
        src = Path(path)
        buf = AudioBuffer.load(src)
        resolved = str(src.resolve())
        short_hash = sha1(resolved.encode("utf-8")).hexdigest()[:6]
        sample_id = f"{_slug(src.stem)}_{short_hash}"
        metadata = SampleMetadata(
            id=sample_id,
            source=source,
            path=str(src),
            instrument=instrument,
            style=style,
            sample_rate=buf.sample_rate,
            duration=round(buf.duration, 6),
            tags=list(tags or []),
        )
        return cls(buffer=buf, metadata=metadata, path=src)

    @classmethod
    def from_buffer(cls, buffer: AudioBuffer, metadata: SampleMetadata) -> Sample:
        """Build a sample from an in-memory buffer and metadata."""
        if not isinstance(buffer, AudioBuffer):
            raise TypeError("buffer must be an AudioBuffer")
        if not isinstance(metadata, SampleMetadata):
            raise TypeError("metadata must be a SampleMetadata")
        path = Path(metadata.path) if metadata.path else None
        return cls(buffer=buffer, metadata=metadata, path=path)

    # ---- analysis ----------------------------------------------------
    def detect_bpm(self) -> float:
        """Estimate tempo with librosa; returns 0.0 for silence/very short audio."""
        librosa = _import_librosa()
        if librosa is None:
            return 0.0
        y, sr = _mono_float(self)
        if y.size < 64 or float(np.sqrt(np.mean(np.square(y)))) < 1e-5:
            return 0.0
        try:
            tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
            value = float(np.atleast_1d(tempo)[0])
            return value if math.isfinite(value) and value > 0 else 0.0
        except _ANALYSIS_ERRORS:
            return 0.0

    def detect_key(self) -> str:
        """Estimate key as e.g. ``"Db major"``; returns ``"unknown"`` on failure."""
        librosa = _import_librosa()
        if librosa is None:
            return "unknown"
        y, sr = _mono_float(self)
        if y.size == 0 or float(np.sqrt(np.mean(np.square(y)))) < 1e-5:
            return "unknown"
        try:
            n_fft = 2048
            while n_fft > 64 and n_fft > y.size:
                n_fft //= 2
            chroma = librosa.feature.chroma_stft(
                y=y, sr=sr, n_fft=n_fft, hop_length=max(1, n_fft // 4), tuning=0.0
            )
            profile = chroma.mean(axis=1)
            if float(profile.sum()) < 1e-8:
                return "unknown"
            best_score = -np.inf
            best: tuple[int, str] | None = None
            for mode, template in (("major", _MAJOR_PROFILE), ("minor", _MINOR_PROFILE)):
                for tonic in range(12):
                    score = float(np.dot(profile, np.roll(template, tonic)))
                    if score > best_score:
                        best_score = score
                        best = (tonic, mode)
            if best is None:
                return "unknown"
            tonic, mode = best
            return f"{_KEY_NAMES[tonic]} {mode}"
        except _ANALYSIS_ERRORS:
            return "unknown"

    def detect_transients(self, sensitivity: float = 0.5) -> list[float]:
        """Onset times in seconds. Higher sensitivity lowers the detection threshold."""
        if not 0.0 <= float(sensitivity) <= 1.0:
            raise ValueError("sensitivity must be in 0..1")
        librosa = _import_librosa()
        if librosa is None:
            return []
        y, sr = _mono_float(self)
        if y.size == 0 or float(np.sqrt(np.mean(np.square(y)))) < 1e-6:
            return []
        delta = 0.01 + (1.0 - float(sensitivity)) * 0.25
        hop_length = min(512, max(64, round(sr * 0.005)))
        try:
            times = librosa.onset.onset_detect(
                y=y,
                sr=sr,
                units="time",
                backtrack=False,
                delta=delta,
                hop_length=hop_length,
            )
            return [float(t) for t in np.atleast_1d(times) if float(t) >= 0.0]
        except _ANALYSIS_ERRORS:
            return []

    def classify_instruments(self) -> list[str]:
        """Heuristic instrument label as a one-element list, e.g. ``["drums"]``."""
        librosa = _import_librosa()
        if librosa is None:
            return ["other"]
        buf = self.buffer
        duration = buf.duration
        if duration <= 0 or buf.rms < 1e-5:
            return ["other"]
        y, sr = _mono_float(self)
        n_fft = min(2048, max(64, 2 ** int(math.log2(max(y.size, 64)))))
        try:
            centroid = float(
                np.mean(librosa.feature.spectral_centroid(y=y, sr=sr, n_fft=n_fft))
            )
        except _ANALYSIS_ERRORS:
            centroid = 0.0
        transients = self.detect_transients(0.5)
        density = len(transients) / duration
        if centroid < 250.0:
            return ["bass"]
        if density >= 4.0 and centroid >= 900.0:
            return ["drums"]
        if duration >= 0.4 and density < 2.0 and 250.0 <= centroid <= 3500.0:
            try:
                flatness = float(
                    np.mean(librosa.feature.spectral_flatness(y=y, sr=sr, n_fft=n_fft))
                )
            except _ANALYSIS_ERRORS:
                flatness = 1.0
            if flatness < 0.2:
                return ["vocal"]
        return ["other"]

    def analyze(self) -> dict[str, Any]:
        """Run all detectors and cache the result in memory and metadata extras."""
        buf = self.buffer
        transients = self.detect_transients(0.5)
        result: dict[str, Any] = {
            "duration": round(buf.duration, 6),
            "sample_rate": buf.sample_rate,
            "channels": buf.channels,
            "peak_db": round(buf.peak_db, 2),
            "rms_db": round(buf.rms_db, 2),
            "bpm": self.detect_bpm(),
            "key": self.detect_key(),
            "transients": transients,
            "estimated_instrument": self.classify_instruments()[0],
        }
        self._analysis = result
        self.metadata.analysis = result
        return dict(result)

    # ---- transforms --------------------------------------------------
    def _derive(self, buffer: AudioBuffer) -> Sample:
        md = self.metadata.model_copy(deep=True)
        _strip_analysis(md)
        md.path = None
        _update_audio_fields(md, buffer)
        return Sample(buffer=buffer, metadata=md, path=None)

    def remove_dc_offset(self) -> Sample:
        """Return a new Sample with DC offset removed from each channel."""
        return self._derive(self.buffer.remove_dc_offset())

    def apply_edge_fades(self, ms: float = 5.0) -> Sample:
        """Return a new Sample with short fade-in/out edge fades."""
        if ms < 0:
            raise ValueError("ms must be non-negative")
        return self._derive(self.buffer.edge_fades(ms))

    # ---- chopping ----------------------------------------------------
    def _clip_metadata(
        self, buffer: AudioBuffer, index: int, *, bpm: float | None = None, bars: float | None = None
    ) -> SampleMetadata:
        md = self.metadata.model_copy(deep=True)
        _strip_analysis(md)
        base = _slug(self.path.stem if self.path is not None else self.metadata.id)
        md.id = f"{base}_{index:02d}"
        md.path = None
        _update_audio_fields(md, buffer)
        if bpm is not None:
            md.bpm = float(bpm)
        if bars is not None:
            md.bars = float(bars)
        return md

    def _make_clip(
        self, start_frame: int, end_frame: int, index: int, *, bpm=None, bars=None
    ) -> Sample:
        clip_buf = AudioBuffer(self.buffer.data[:, start_frame:end_frame].copy(), self.buffer.sample_rate)
        md = self._clip_metadata(clip_buf, index, bpm=bpm, bars=bars)
        return Sample(buffer=clip_buf, metadata=md, path=None)

    def chop(
        self,
        mode: str = "bars",
        bars: int = 1,
        target_bpm: float = 134.0,
        align_to_grid: bool = True,
        offset_s: float = 0.0,
        *,
        count: int | None = None,
        sensitivity: float = 0.5,
        min_length_s: float = 0.05,
    ) -> list[Sample]:
        """Slice into clips.

        Modes:
        - ``"bars"``: consecutive full windows of ``bars`` 4/4 bars at
          ``target_bpm`` starting at ``offset_s``; truncated remainders are
          dropped. Clip metadata gets ``bpm=target_bpm`` and ``bars=bars``.
        - ``"equal"``: ``count`` near-equal clips (default 4).
        - ``"transients"``: clips between detected onsets, merging segments
          shorter than ``min_length_s``.

        ``align_to_grid`` keeps bar boundaries on the rounded sample grid
        (offsets are always honored as the grid origin).
        """
        sr = self.buffer.sample_rate
        frames = self.buffer.frames
        if frames == 0:
            return []
        if offset_s < 0:
            raise ValueError("offset_s must be non-negative")
        start_frame = round(offset_s * sr)
        if start_frame >= frames:
            return []

        if mode == "bars":
            if bars <= 0:
                raise ValueError("bars must be > 0")
            if target_bpm <= 0:
                raise ValueError("target_bpm must be > 0")
            step = round(sr * 60.0 / target_bpm * 4.0 * bars)
            if step <= 0:
                raise ValueError("bar length computed to zero samples")
            clips: list[Sample] = []
            pos = start_frame
            idx = 1
            while pos + step <= frames:
                clips.append(
                    self._make_clip(pos, pos + step, idx, bpm=target_bpm, bars=bars)
                )
                pos += step
                idx += 1
            return clips
        if mode == "equal":
            parts = 4 if count is None else int(count)
            if parts < 1:
                raise ValueError("count must be >= 1")
            if parts > frames:
                raise ValueError("count cannot exceed number of frames")
            clips = []
            for i in range(parts):
                a = start_frame + round(i * (frames - start_frame) / parts)
                b = start_frame + round((i + 1) * (frames - start_frame) / parts)
                if b > a:
                    clips.append(self._make_clip(a, b, i + 1))
            return clips
        if mode == "transients":
            if min_length_s < 0:
                raise ValueError("min_length_s must be non-negative")
            min_frames = max(1, round(min_length_s * sr))
            onsets = self.detect_transients(sensitivity)
            segments: list[tuple[int, int]] = []
            seg_start = start_frame
            for t in onsets:
                cut = round(t * sr)
                if cut <= seg_start or cut >= frames:
                    continue
                if cut - seg_start >= min_frames:
                    segments.append((seg_start, cut))
                    seg_start = cut
            if frames - seg_start > 0:
                if segments and frames - seg_start < min_frames:
                    segments[-1] = (segments[-1][0], frames)
                elif frames - seg_start >= min_frames or not segments:
                    segments.append((seg_start, frames))
            return [
                self._make_clip(a, b, i + 1) for i, (a, b) in enumerate(segments)
            ]
        raise ValueError(f"unknown chop mode {mode!r}; expected bars, equal or transients")

    # ---- validation / metadata --------------------------------------
    def validate(self) -> list[str]:
        """Return a list of issues; empty means valid.

        Thresholds: clipping when peak > -0.1 dBFS, silence when RMS < -60
        dBFS, too short when duration < 50 ms, plus sample-rate mismatch and
        non-finite samples.
        """
        issues: list[str] = []
        buf = self.buffer
        if not np.all(np.isfinite(buf.data)):
            issues.append("non-finite samples detected")
        if buf.duration <= 0 or buf.duration < 0.05:
            issues.append("too short: duration < 50 ms")
        if buf.frames == 0 or buf.rms_db < -60.0:
            issues.append("silence: RMS below -60 dBFS")
        if buf.frames > 0 and buf.peak_db > -0.1:
            issues.append("clipping: peak above -0.1 dBFS")
        if (
            self.metadata.sample_rate is not None
            and int(self.metadata.sample_rate) != buf.sample_rate
        ):
            issues.append(
                f"sample rate mismatch: metadata {self.metadata.sample_rate} != buffer {buf.sample_rate}"
            )
        return issues

    def to_metadata(self) -> SampleMetadata:
        return self.metadata


__all__ = ["Sample"]
