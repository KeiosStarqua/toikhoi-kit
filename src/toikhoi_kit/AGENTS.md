# toikhoi_kit — SDK package

## Purpose

Reusable, song-agnostic music production SDK. The `tk` CLI in `cli/` is the only entry point
that wires modules together for shell use; everything else is importable library code.

## Ownership

Owns all library modules under `src/toikhoi_kit/`. Tests live in `tests/`; YAML presets in
`presets/`; user-facing docs in `docs/`.

## Local Contracts

### Core contracts (`core/`)

```python
from toikhoi_kit.core import (
    AudioBuffer,
    TempoMap,
    SampleMetadata,
    MusicRequest,
    GenerationJob,
    ArrangementIR,
    AutomationPoint,
    AudioInfo,
    SAMPLE_RATE,
    PPQ,
    SUPERCLOCK_PER_SECOND,
    seconds_to_samples,
    samples_to_seconds,
    beats_to_seconds,
    seconds_to_beats,
    beats_to_samples,
    bars_to_samples,
    seconds_to_superclocks,
    superclocks_to_seconds,
    seconds_to_ticks,
    mix_buffers,
)
```

- `AudioBuffer`: float32 `(channels, frames)`, non-destructive. Key API: `.data`, `.sample_rate`,
  `.channels`, `.frames`, `.duration`, `.peak`, `.peak_db`, `.rms`, `.rms_db`, `.lufs`,
  `.is_clipping`, `.trim(start,end)`, `.resample(sr)`, `.normalize(target_db=-3)`,
  `.with_gain(db)`, `.fade_in(ms)`, `.fade_out(ms)`, `.edge_fades(ms)`, `.reverse()`,
  `.to_mono()`, `.to_stereo()`, `.remove_dc_offset()`, `.apply_envelope(env)`,
  `.pad(before,after)`, `.copy()`, `.save(path, subtype=None)`, `.info()`,
  `AudioBuffer.load(path, sr=None)`, `AudioBuffer.silence(...)`, `AudioBuffer.noise(...)`,
  `mix_buffers(buffers, gains_db=None)`.
- `TempoMap(bpm, beats_per_bar=4, sample_rate=48000)`: `.samples_per_beat`, `.samples_per_bar`,
  `.beats_to_seconds`, `.seconds_to_beats`, `.beats_to_samples`, `.samples_to_beats`,
  `.bars_to_samples`, `.samples_to_bars`, `.bar_time(bar)`, `.beat_time(beat)`.
- Models: `SampleMetadata` (`id, source, path, instrument, style, bpm, bars, key,
  sample_rate, duration, tags`), `MusicRequest` (`instrument, bpm, key, bars, prompt,
  style, duration_seconds`), `GenerationJob` (`id, provider, status, request, outputs, error`),
  `ArrangementIR` (`name, bpm, key, beats_per_bar, sections, tracks`), `AutomationPoint`.
- Core types never import DAW, provider or CLI code.
- `arrangement` produces an `ArrangementIR`; DAW adapters translate IR to a target format.
- `providers` persists jobs and never stores API keys.

### Module map

| Area | Files | Public API |
|---|---|---|
| core/audio | `core/*`, `audio/*` | `AudioBuffer`, `TempoMap`, `AudioInfo` |
| dsp | `dsp/*` | functions + `Chain`, effect classes, detection |
| analysis | `analysis/*` | `tempo`, `analyze`, `onset_times`, `energy_curve`, spectral features, `estimate_key`, `waveform_report`, `scan_waveforms` |
| vocal | `vocal/*` | `VocalAnalyzer`, `VocalReport` |
| theory | `theory/*` | `HarmonyEngine`, `ProgressionReport`, `Chord` |
| midi | `midi/*` | `Note`, `write_midi`, `read_midi`, `MidiClip` |
| rhythm | `rhythm/*`, `presets/drums/*` | `DrumPattern`, `load_preset`, `list_presets`, `render_pattern` |
| synthesis | `synthesis/*` | `adsr`, oscillators, `drum_hit`, `render_drum_pattern` |
| samples | `samples/*` | `Sample`, `SampleRegistry` |
| arrangement | `arrangement/*` | `Song`, `Section`, `load_song`, `save_song`, `diff_arrangements` |
| mixing | `mixing/*` | `gain_stage`, `sidechain_duck`, `apply_automation`, `mix_tracks` |
| mastering | `mastering/*` | `lufs`, `normalize_loudness`, `limit_peak`, `master`, `analyze_master` |
| providers | `providers/*` | `MusicProvider` protocol, `MozartProvider`, `ProviderError`, `LocalProvider` |
| daw/ardour | `daw/ardour/*` | `ArdourSession` inspect/render/create, `track_*`, `region_*`, `plugin_*`, automation helpers |
| pipeline | `pipeline/*` | `Pipeline`, `PipelineStage`, stage cache, `run_pipeline` |
| skills | `skills/*` | bundled Markdown skills, `list_skills`, `get_skill`, `install_command`, `run_install` |
| cli | `cli/*` | Typer `app` exposing `tk` subcommands for every module |

### Pipeline caching

Stages declare `depends_on` and `config_keys`. The cache key is a SHA-256 of the stage's
selected config, the pipeline seed and upstream stage keys; manifests live in
`<workdir>/.toikhoi/manifest.json`.

## Work Guidance

- Module folders use `__init__.py` re-exports for their public API; keep public surfaces small
  and typed.
- Deterministic algorithms accept/use an explicit `seed`; default seeds are fixed.
- `cli`: `tk` follows herdr-core output mode — a TTY stdout gets the short human view, piped
  stdout (scripts/agents) gets JSON automatically, `--json` forces JSON anywhere; errors are a
  JSON envelope on stderr in JSON mode, and `tk skills show`/`--skills` always print raw Markdown.
- `tk` commands use `_emit(data, human, as_json)` so every command computes both forms instead
  of branching on TTY inline; tests patch `toikhoi_kit.cli._stdout_is_tty` for the human view.
- Never hardcode song names, vocal paths, BPMs, keys, session names or absolute paths.
- Do not add heavy AI deps at import time; keep them under the optional `ai` extra.
- Pipeline stage boundaries intentionally catch broad exceptions to record them in the manifest;
  CLI commands report errors cleanly (`pyproject.toml` ruff ignores).

## Verification

- `uv run pytest tests/test_<area>*.py`
- `uv run ruff check src tests`
- `uv run ruff format --check src tests`
- `uv run mypy src/toikhoi_kit`

## Child DOX Index

None.
