"""Composable effect chains and callable effect wrappers."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol

from ..core import AudioBuffer
from . import dynamics, effects, filters
from ._util import db_to_linear, ensure_buffer, make_buffer, validate_finite


class Effect(Protocol):
    """Anything with a ``process(buffer) -> AudioBuffer`` method."""

    def process(self, buffer: AudioBuffer) -> AudioBuffer: ...


EffectLike = Effect | Callable[[AudioBuffer], AudioBuffer]


class _BaseEffect:
    def process(self, buffer: AudioBuffer) -> AudioBuffer:  # pragma: no cover - abstract
        raise NotImplementedError

    def __call__(self, buffer: AudioBuffer) -> AudioBuffer:
        return self.process(buffer)


class Chain:
    """Apply a sequence of effects or callables left to right."""

    def __init__(self, effects: Iterable[EffectLike] = ()):
        try:
            self.effects = list(effects)
        except TypeError as exc:
            raise ValueError("effects must be an iterable") from exc
        for effect in self.effects:
            if not callable(effect) and not callable(getattr(effect, "process", None)):
                raise ValueError(  # noqa: TRY004
                    "each effect must be callable or define process(buffer)"
                )

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        buf = ensure_buffer(buffer)
        if not self.effects:
            return buf.copy()
        for effect in self.effects:
            processor = getattr(effect, "process", None)
            result = processor(buf) if callable(processor) else effect(buf)  # type: ignore[operator]
            if not isinstance(result, AudioBuffer):
                raise ValueError("effect did not return an AudioBuffer")  # noqa: TRY004
            buf = result
        return buf

    def __call__(self, buffer: AudioBuffer) -> AudioBuffer:
        return self.process(buffer)


class Gain(_BaseEffect):
    """Apply gain in dB."""

    def __init__(self, db: float = 0.0):
        self.db = validate_finite(db, "db")

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        buf = ensure_buffer(buffer)
        return make_buffer(buf.data * db_to_linear(self.db), buf.sample_rate)


class HighPass(_BaseEffect):
    def __init__(self, hz: float, order: int = 4):
        self.hz = hz
        self.order = order

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return filters.highpass(buffer, self.hz, self.order)


class LowPass(_BaseEffect):
    def __init__(self, hz: float, order: int = 4):
        self.hz = hz
        self.order = order

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return filters.lowpass(buffer, self.hz, self.order)


class BandPass(_BaseEffect):
    def __init__(self, low_hz: float, high_hz: float, order: int = 4):
        self.low_hz = low_hz
        self.high_hz = high_hz
        self.order = order

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return filters.bandpass(buffer, self.low_hz, self.high_hz, self.order)


class Notch(_BaseEffect):
    def __init__(self, hz: float, q: float = 30.0):
        self.hz = hz
        self.q = q

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return filters.notch(buffer, self.hz, self.q)


class Compressor(_BaseEffect):
    def __init__(
        self,
        threshold_db: float = -18.0,
        ratio: float = 3.0,
        attack_ms: float = 15.0,
        release_ms: float = 120.0,
        makeup_db: float = 0.0,
    ):
        self.threshold_db = threshold_db
        self.ratio = ratio
        self.attack_ms = attack_ms
        self.release_ms = release_ms
        self.makeup_db = makeup_db

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return dynamics.compress(
            buffer,
            self.threshold_db,
            self.ratio,
            self.attack_ms,
            self.release_ms,
            self.makeup_db,
        )


class Limiter(_BaseEffect):
    def __init__(self, ceiling_db: float = -1.0):
        self.ceiling_db = ceiling_db

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return dynamics.limit(buffer, self.ceiling_db)


class Gate(_BaseEffect):
    def __init__(self, threshold_db: float = -45.0, ratio: float = 4.0):
        self.threshold_db = threshold_db
        self.ratio = ratio

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return dynamics.gate(buffer, self.threshold_db, self.ratio)


class Reverb(_BaseEffect):
    def __init__(self, wet: float = 0.2, room: float = 0.5, damping: float = 0.5, seed: int = 0):
        self.wet = wet
        self.room = room
        self.damping = damping
        self.seed = seed

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return effects.reverb(buffer, self.wet, self.room, self.damping, self.seed)


class Delay(_BaseEffect):
    def __init__(self, time_s: float = 0.25, feedback: float = 0.3, mix: float = 0.25):
        self.time_s = time_s
        self.feedback = feedback
        self.mix = mix

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return effects.delay(buffer, self.time_s, self.feedback, self.mix)


class Chorus(_BaseEffect):
    def __init__(self, depth: float = 0.5, rate_hz: float = 0.5, mix: float = 0.3):
        self.depth = depth
        self.rate_hz = rate_hz
        self.mix = mix

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return effects.chorus(buffer, self.depth, self.rate_hz, self.mix)


class Saturator(_BaseEffect):
    def __init__(self, drive_db: float = 6.0):
        self.drive_db = drive_db

    def process(self, buffer: AudioBuffer) -> AudioBuffer:
        return effects.saturate(buffer, self.drive_db)
