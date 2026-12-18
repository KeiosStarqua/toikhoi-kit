"""Time and pitch manipulation via librosa's phase vocoder."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer, make_buffer, validate_finite


def _n_fft_for(frames: int) -> int:
    size = 256
    while size * 2 <= min(2048, frames):
        size *= 2
    return size


def _process_channels(buffer: AudioBuffer, transform) -> AudioBuffer:
    outputs = [
        np.asarray(transform(buffer.data[ch].astype(np.float32)), dtype=np.float32)
        for ch in range(buffer.channels)
    ]
    length = min(len(out) for out in outputs)
    data = np.stack([out[:length] for out in outputs])
    return make_buffer(data, buffer.sample_rate)


def time_stretch(buffer: AudioBuffer, rate: float = 1.0) -> AudioBuffer:
    """Change duration by ``rate`` (>1 faster) without changing pitch.

    Short (<0.1 s) or silent buffers are returned unchanged as a safe default.
    """
    buf = ensure_buffer(buffer)
    factor = validate_finite(rate, "rate")
    if factor <= 0.0:
        raise ValueError("rate must be positive")
    if factor == 1.0 or buf.frames == 0:
        return buf.copy()
    if buf.duration < 0.1 or buf.frames < 256:
        return buf.copy()
    if buf.peak == 0.0:
        out_frames = max(1, round(buf.frames / factor))
        return AudioBuffer(np.zeros((buf.channels, out_frames), dtype=np.float32), buf.sample_rate)
    import librosa

    n_fft = _n_fft_for(buf.frames)
    return _process_channels(
        buf,
        lambda y: librosa.effects.time_stretch(y, rate=factor, n_fft=n_fft),
    )


def pitch_shift(buffer: AudioBuffer, semitones: float = 0.0) -> AudioBuffer:
    """Shift pitch by ``semitones`` while preserving length and sample rate.

    Short (<0.1 s) or silent buffers are returned unchanged as a safe default.
    """
    buf = ensure_buffer(buffer)
    steps = validate_finite(semitones, "semitones")
    if steps == 0.0 or buf.frames == 0:
        return buf.copy()
    if buf.duration < 0.1 or buf.frames < 256 or buf.peak == 0.0:
        return buf.copy()
    import librosa

    n_fft = _n_fft_for(buf.frames)
    hop = max(1, n_fft // 4)
    out = _process_channels(
        buf,
        lambda y: librosa.effects.pitch_shift(
            y, sr=buf.sample_rate, n_steps=steps, n_fft=n_fft, hop_length=hop
        ),
    )
    if out.frames != buf.frames:
        # Keep the original timeline length for downstream scheduling.
        if out.frames > buf.frames:
            data = out.data[:, : buf.frames]
        else:
            pad = buf.frames - out.frames
            data = np.pad(out.data, ((0, 0), (0, pad)))
        return make_buffer(data, buf.sample_rate)
    return out
