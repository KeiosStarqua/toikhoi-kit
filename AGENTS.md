# toikhoi-kit — agent notes

**toikhoi-kit** is a standalone, song-agnostic Music Production SDK. The package is
`toikhoi_kit`, the CLI is `tk`. Never hardcode a song, vocal file, BPM, key, chord
progression, Ardour session name or absolute local path in SDK code or presets.

## Non-negotiables

- Python 3.12, managed by `uv`: run `uv run pytest`, `uv run tk ...`, `uv run ruff check`.
- Do not edit `pyproject.toml` / `uv.lock` unless you are the lead; ask for dependencies.
- All audio uses `toikhoi_kit.core.AudioBuffer`: float32, shape `(channels, frames)`,
  non-destructive processing (methods return new buffers).
- Do not write to source audio; outputs go to caller-specified paths.
- Deterministic algorithms accept/use an explicit `seed`; default seeds are fixed.
- Module folders use `__init__.py` re-exports for their public API.
- Keep APIs typed, small and documented (one-line docstrings are enough for trivial code).
- Each module ships unit tests under `tests/` using synthetic audio fixtures only.
- No network calls in tests: mock providers/DAW commands.
- Do not add heavy AI deps (`torch`, `demucs`, ...) at import time; keep them optional.
- Runtime dependencies available: numpy, scipy, soundfile, soxr, librosa, pyloudnorm,
  pedalboard, music21, pretty_midi, mido, typer, rich, pydantic, pyyaml, httpx.
  Dev: pytest, hypothesis, ruff, mypy.
- Other agents are editing sibling folders in the same workspace. Touch only files you own.

## Core contracts (already implemented in `src/toikhoi_kit/core/`)

```python
from toikhoi_kit.core import (
    AudioBuffer, TempoMap, SampleMetadata, MusicRequest, GenerationJob,
    ArrangementIR, AutomationPoint, AudioInfo,
    SAMPLE_RATE, PPQ, SUPERCLOCK_PER_SECOND,
    seconds_to_samples, samples_to_seconds, beats_to_seconds, seconds_to_beats,
    beats_to_samples, bars_to_samples, seconds_to_superclocks,
    superclocks_to_seconds, seconds_to_ticks, mix_buffers,
)
```

`AudioBuffer` key API: `.data` (channels, frames), `.sample_rate`, `.channels`, `.frames`,
`.duration`, `.peak`, `.peak_db`, `.rms`, `.rms_db`, `.lufs`, `.is_clipping`,
`.trim(start,end)`, `.resample(sr)`, `.normalize(target_db=-3)`, `.with_gain(db)`,
`.fade_in(ms)`, `.fade_out(ms)`, `.edge_fades(ms)`, `.reverse()`, `.to_mono()`,
`.to_stereo()`, `.remove_dc_offset()`, `.apply_envelope(env)`, `.pad(before,after)`,
`.copy()`, `.save(path, subtype=None)`, `.info()`, `AudioBuffer.load(path, sr=None)`,
`AudioBuffer.silence(...)`, `AudioBuffer.noise(...)`, `mix_buffers(buffers, gains_db=None)`.

`TempoMap(bpm, beats_per_bar=4, sample_rate=48000)`: `.samples_per_beat`, `.samples_per_bar`,
`.beats_to_seconds`, `.seconds_to_beats`, `.beats_to_samples`, `.samples_to_beats`,
`.bars_to_samples`, `.samples_to_bars`, `.bar_time(bar)`, `.beat_time(beat)`.

Models: `SampleMetadata` (`id, source, path, instrument, style, bpm, bars, key,
sample_rate, duration, tags`), `MusicRequest` (`instrument, bpm, key, bars, prompt,
style, duration_seconds`), `GenerationJob` (`id, provider, status, request, outputs, error`),
`ArrangementIR` (`name, bpm, key, beats_per_bar, sections, tracks`), `AutomationPoint`.

## Module ownership (for parallel build-out)

| Area | Files | Public API |
|---|---|---|
| core/audio | `core/*`, `audio/*` | `AudioBuffer`, `TempoMap`, `AudioInfo` |
| dsp | `dsp/*` | functions + `Chain`, effect classes, detection |
| analysis | `analysis/*` | `tempo`, `analyze`, `onset_times`, `energy_curve`, spectral features, `estimate_key` |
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
| cli | `cli/*` | Typer `app` exposing `tk` subcommands for every module |

## Verification

- Run tests with `uv run pytest tests/test_<area>*.py`.
- Keep tests fast (<5 s each) with short synthetic audio (0.5–2 s, 8–16 kHz where possible;
  48 kHz for timing-critical tests).
- Do not leave scratch files in the repo.
