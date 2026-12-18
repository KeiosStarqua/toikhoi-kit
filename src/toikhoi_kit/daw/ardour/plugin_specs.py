"""LV2 plug-in specs supported by Ardour session XML plugin editing."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PluginParameter:
    """One LV2 control port exposed as an Ardour Controllable."""

    port: int
    symbol: str
    name: str
    default: str
    flags: str = ""

    @property
    def is_toggle(self) -> bool:
        return "Toggle" in self.flags.split(",")


@dataclass(frozen=True)
class PluginSpec:
    """A supported LV2 plug-in: display name, URI and control ports."""

    name: str
    uri: str
    parameters: tuple[PluginParameter, ...] = ()
    channels: int = 2


def _number(value: float) -> str:
    return f"{float(value):.10g}"


def _p(
    port: int,
    symbol: str,
    name: str,
    default: float | str,
    *,
    toggle: bool = False,
) -> PluginParameter:
    text = _number(default) if isinstance(default, (int, float)) else str(default)
    return PluginParameter(
        port=port,
        symbol=symbol,
        name=name,
        default=text,
        flags="Toggle" if toggle else "",
    )


def _eq_parameters() -> tuple[PluginParameter, ...]:
    params = [
        _p(4, "enabled", "Enabled", 1, toggle=True),
        _p(5, "g_in", "Input gain", 1),
        _p(6, "g_out", "Output gain", 1),
        _p(7, "mode", "Equalizer mode", 0),
    ]
    frequencies = (16, 40, 100, 250, 630, 1600, 4000, 10000)
    for band, frequency in enumerate(frequencies):
        base = 28 + 11 * band
        params.extend(
            [
                _p(base + 0, f"ft_{band}", f"Filter type {band}", 0),
                _p(base + 1, f"fm_{band}", f"Filter mode {band}", 0),
                _p(base + 2, f"s_{band}", f"Filter slope {band}", 0),
                _p(base + 3, f"xs_{band}", f"Filter solo {band}", 0, toggle=True),
                _p(base + 4, f"xm_{band}", f"Filter mute {band}", 0, toggle=True),
                _p(base + 5, f"f_{band}", f"Frequency {band}", frequency),
                _p(base + 6, f"w_{band}", f"Filter Width {band}", 4),
                _p(base + 7, f"g_{band}", f"Gain {band}", 1),
                _p(base + 8, f"q_{band}", f"Quality factor {band}", 0),
                _p(base + 9, f"hue_{band}", f"Hue {band}", band * 0.125),
            ]
        )
    return tuple(params)


_LSP_COMPRESSOR_PARAMS = (
    _p(8, "enabled", "Enabled", 1, toggle=True),
    _p(9, "g_in", "Input gain", 1),
    _p(10, "g_out", "Output gain", 1),
    _p(16, "sscs", "Split sidechain source", 0),
    _p(17, "sct", "Sidechain type", 0),
    _p(18, "scm", "Sidechain mode", 1),
    _p(19, "sla", "Sidechain lookahead", 0),
    _p(21, "scs", "Sidechain source", 0),
    _p(22, "scr", "Sidechain reactivity", 10),
    _p(23, "scp", "Sidechain preamp", 1),
    _p(24, "shpm", "High-pass filter mode", 0),
    _p(25, "shpf", "High-pass filter frequency", 10),
    _p(26, "slpm", "Low-pass filter mode", 0),
    _p(27, "slpf", "Low-pass filter frequency", 20000),
    _p(28, "cm", "Compression mode", 0),
    _p(29, "al", "Attack threshold", 0.25119),
    _p(30, "at", "Attack time", 20),
    _p(31, "rrl", "Release threshold", 0),
    _p(32, "rt", "Release time", 100),
    _p(33, "hold", "Hold time", 0),
    _p(34, "cr", "Ratio", 4),
    _p(35, "kn", "Knee", 0.50118),
    _p(36, "bth", "Boost threshold", 0.000251),
    _p(37, "bsa", "Boost signal amount", 1.99526),
    _p(38, "mk", "Makeup gain", 1),
    _p(39, "cdr", "Dry gain", 0),
    _p(40, "cwt", "Wet gain", 1),
    _p(41, "cdw", "Dry/Wet balance", 100),
)

_LSP_DEESSER_PARAMS = (
    _p(4, "enabled", "Enabled", 1, toggle=True),
    _p(5, "g_in", "Input gain", 1),
    _p(6, "g_out", "Output gain", 1),
    _p(8, "ssplit", "Stereo split", 0, toggle=True),
    _p(9, "slink", "Stereo linking", 0),
    _p(19, "sct", "Sidechain type", 0),
    _p(20, "scm", "Sidechain mode", 1),
    _p(21, "scs", "Sidechain source", 0),
    _p(22, "scsl", "Sidechain source L", 2),
    _p(23, "scsr", "Sidechain source R", 3),
    _p(24, "sla", "Sidechain lookahead", 0),
    _p(26, "scr", "Sidechain reactivity", 10),
    _p(27, "scp", "Sidechain preamp", 1),
    _p(28, "react", "FFT reactivity", 0.2),
    _p(29, "shift", "Shift gain", 1),
    _p(36, "xsplit", "Enable frequency split", 2),
    _p(37, "slope", "Frequency split slope", 1),
    _p(38, "split", "Split frequency", 1500),
    _p(39, "xlink", "Crossover band linkage", 0),
    _p(40, "hpf_s", "High-pass filter slope", 1),
    _p(41, "hpf_f", "High-pass filter frequency", 2000),
    _p(42, "hpf_q", "High-pass filter qualifty factor", 0),
    _p(43, "lpf_s", "Low-pass filter slope", 0),
    _p(44, "lpf_f", "Low-pass filter frequency", 10000),
    _p(45, "lpf_q", "Low-pass filter qualifty factor", 0),
    _p(46, "pk1_on", "Peak filter 1 on", 1, toggle=True),
    _p(47, "pk1_f", "Peak filter 1 frequency", 4000),
    _p(48, "pk1_g", "Peak filter 1 gain", 1.41254),
    _p(49, "pk1_q", "Peak filter 1 qualifty factor", 4),
    _p(50, "pk2_on", "Peak filter 2 on", 0, toggle=True),
    _p(51, "pk2_f", "Peak filter 2 frequency", 6000),
    _p(52, "pk2_g", "Peak filter 2 gain", 1.41254),
    _p(53, "pk2_q", "Peak filter 2 qualifty factor", 4),
    _p(54, "thresh", "Threshold", 0.25119),
    _p(55, "att", "Attack time", 10),
    _p(56, "rel", "Release time", 30),
    _p(57, "hold", "Hold time", 0),
    _p(58, "ratio", "Ratio", 4),
    _p(59, "knee", "Knee", 0.50118),
)

_LSP_LIMITER_PARAMS = (
    _p(8, "enabled", "Enabled", 1, toggle=True),
    _p(9, "g_in", "Input gain", 1),
    _p(10, "g_out", "Output gain", 1),
    _p(11, "scp", "Sidechain preamp", 1),
    _p(12, "alr", "Automatic level regulation", 1, toggle=True),
    _p(13, "alr_at", "Automatic level regulation attack time", 5),
    _p(14, "alr_rt", "Automatic level regulation release time", 50),
    _p(15, "mode", "Operating mode", 0),
    _p(16, "th", "Threshold", 1),
    _p(17, "knee", "Knee level", 1),
    _p(18, "boost", "Gain boost", 1, toggle=True),
    _p(19, "lk", "Lookahead", 5),
    _p(20, "at", "Attack time", 5),
    _p(21, "rt", "Release time", 5),
    _p(22, "ovs", "Oversampling", 0),
    _p(23, "dith", "Dithering", 0),
    _p(26, "extsc", "Sidechain type", 0),
    _p(27, "slink", "Stereo linking", 100),
    _p(44, "smooth", "Knee smooth", -5),
)

SUPPORTED_PLUGINS: dict[str, PluginSpec] = {
    "lsp-parametric-eq": PluginSpec(
        name="LSP Parametric EQ",
        uri="http://lsp-plug.in/plugins/lv2/para_equalizer_x8_stereo",
        parameters=_eq_parameters(),
    ),
    "lsp-compressor": PluginSpec(
        name="LSP Compressor",
        uri="http://lsp-plug.in/plugins/lv2/compressor_stereo",
        parameters=_LSP_COMPRESSOR_PARAMS,
    ),
    "lsp-deesser": PluginSpec(
        name="LSP Deesser",
        uri="http://lsp-plug.in/plugins/lv2/deesser_stereo",
        parameters=_LSP_DEESSER_PARAMS,
    ),
    "airwindows-consolidated": PluginSpec(
        name="Airwindows Consolidated",
        uri="https://airwindows.com//plugins/Airwindows_Consolidated",
    ),
    "lsp-limiter": PluginSpec(
        name="LSP Limiter",
        uri="http://lsp-plug.in/plugins/lv2/limiter_stereo",
        parameters=_LSP_LIMITER_PARAMS,
    ),
}


def resolve_plugin_spec(plugin: str | PluginSpec) -> PluginSpec:
    """Resolve a supported plugin key, display name or LV2 URI to a spec."""
    if isinstance(plugin, PluginSpec):
        return plugin
    key = str(plugin).strip()
    spec = SUPPORTED_PLUGINS.get(key)
    if spec is not None:
        return spec
    for candidate in SUPPORTED_PLUGINS.values():
        if key in (candidate.name, candidate.uri, candidate.uri.rsplit("/", 1)[-1]):
            return candidate
    supported = ", ".join(SUPPORTED_PLUGINS)
    raise ValueError(f"unknown plugin {plugin!r}; supported: {supported}")


__all__ = [
    "SUPPORTED_PLUGINS",
    "PluginParameter",
    "PluginSpec",
    "resolve_plugin_spec",
]
