"""DSP layer: filters, dynamics, envelopes, spatial, effects, time and detection."""

from .chain import (
    BandPass,
    Chain,
    Chorus,
    Compressor,
    Delay,
    Gain,
    Gate,
    HighPass,
    Limiter,
    LowPass,
    Notch,
    Reverb,
    Saturator,
)
from .detect import (
    ClippingInfo,
    detect_clipping,
    detect_silence,
    detect_transients,
)
from .dynamics import compress, gate, limit
from .effects import chorus, delay, reverb, saturate
from .envelope import adsr, apply_envelope, envelope_follow
from .filters import bandpass, highpass, lowpass, notch
from .spatial import mid_side, pan, stereo_width
from .time import pitch_shift, time_stretch

__all__ = [
    "BandPass",
    "Chain",
    "Chorus",
    "ClippingInfo",
    "Compressor",
    "Delay",
    "Gain",
    "Gate",
    "HighPass",
    "Limiter",
    "LowPass",
    "Notch",
    "Reverb",
    "Saturator",
    "adsr",
    "apply_envelope",
    "bandpass",
    "chorus",
    "compress",
    "delay",
    "detect_clipping",
    "detect_silence",
    "detect_transients",
    "envelope_follow",
    "gate",
    "highpass",
    "limit",
    "lowpass",
    "mid_side",
    "notch",
    "pan",
    "pitch_shift",
    "reverb",
    "saturate",
    "stereo_width",
    "time_stretch",
]
