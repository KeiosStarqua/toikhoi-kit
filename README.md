# toikhoi-kit

**Toikhoi Kit** — a programmable music production toolkit for audio processing, music
intelligence, AI-assisted composition, and DAW automation.

The package is `toikhoi_kit`, the CLI is `tk`. The SDK is song-agnostic: projects depend on
`toikhoi-kit`, never the other way around.

```python
from toikhoi_kit.audio import AudioBuffer
from toikhoi_kit.vocal import VocalAnalyzer
from toikhoi_kit.dsp import Chain, HighPass, Compressor, Reverb
from toikhoi_kit.arrangement import Song
from toikhoi_kit.rhythm import load_preset
from toikhoi_kit.daw.ardour import ArdourSession, render_session
from toikhoi_kit.providers import MozartProvider
```

## CLI

```sh
tk --version
tk audio inspect vocal.wav --json
tk audio normalize vocal.wav --out vocal_norm.wav --target-db -1
tk vocal analyze vocal.wav --bpm 134 --key "Db major"
tk vocal phrases|pitch|intensity vocal.wav
tk harmony validate chords.yaml
tk harmony suggest --key "C major" --bars 4
tk rhythm list
tk rhythm render --style bedroom-pop --out drums.wav --bpm 134
tk rhythm generate --style bedroom-pop --out drums.mid --bpm 134
tk sample ingest loop.wav --registry library/samples/registry.json --style bedroom-pop
tk sample analyze loop.wav
tk sample chop loop.wav --mode bars --bars 1 --bpm 134 --out-dir samples/chops
tk sample search --registry library/samples/registry.json --instrument drums
tk sample validate --all --registry library/samples/registry.json
tk dsp compress vocal.wav --out vocal_comp.wav
tk dsp filter vocal.wav --out vocal_filt.wav --highpass 80 --lowpass 6000
tk dsp spectrogram vocal.wav --out vocal_spec.png
tk arrange inspect arrangement.yaml
tk arrange validate arrangement.yaml
tk arrange diff old.yaml new.yaml
tk arrange build arrangement.yaml --out arrangement.ir.json
tk mix gain-stage kick.wav bass.wav
tk mix sidechain kick.wav bass.wav --out bass_ducked.wav --depth-db -6
tk qc audio mix.wav
tk qc arrangement arrangement.yaml
tk qc session v6
tk pipeline run pipeline.yaml --workdir out
tk generate sample --provider mozart --prompt "warm Rhodes loop" --bpm 134 --key "Db major" --dry-run
tk generate sample --provider local --prompt "test tone" --out-dir generated
tk daw ardour inspect v6
tk daw ardour copy v6 v7
tk daw ardour render v6 --out renders/v6.wav --bits 24 --dry-run

# Agent skills
tk --skills
tk skills list
tk skills show tk-vocal-harmony
tk skills install                     # delegates to bunx skills, falls back to npx skills
tk skills install --dry-run --skill 'tk-*'
```

All commands support `--help`. Output follows herdr-core: a terminal (TTY) gets the short human
view, piped stdout (scripts/agents) gets JSON automatically, and `--json` forces JSON even in a
terminal. Commands never overwrite their source audio in place.

## Modules

| Module | Responsibility |
| --- | --- |
| `core` | `AudioBuffer` (float32, channels×frames), `TempoMap`, timebase, Pydantic models |
| `audio` | Buffer load/save/mix helpers |
| `dsp` | Filters, dynamics, envelopes, spatial, effects, time/pitch, detection, `Chain` |
| `analysis` | Tempo/beats, onsets, energy/spectral curves, key estimate, summary report |
| `vocal` | `VocalAnalyzer` → pitch contour, phrases, breath, silence, intensity regions |
| `theory` | `HarmonyEngine`: chord parse/validate/suggest, melody analysis, bassline, voicings |
| `midi` | Beat-based `Note`, `MidiClip`, SMF read/write (960 PPQ default) |
| `rhythm` | `DrumPattern`, deterministic humanize, MIDI export, render, YAML preset library |
| `synthesis` | ADSR, oscillators, drum one-shots, deterministic pattern rendering |
| `samples` | Ingest, analyze, chop (bars/equal/transients), validate, JSON `SampleRegistry` |
| `arrangement` | `Song`/`Section` → DAW-agnostic `ArrangementIR`, YAML, validation, diff |
| `mixing` | Gain staging, sidechain ducking, gain automation, track mixdown |
| `mastering` | LUFS, true peak, peak limiting, loudness normalization, QC report |
| `providers` | `MusicProvider` protocol, `JobStore`, `MozartProvider`, `LocalProvider` |
| `daw.ardour` | Session XML inspection, session copy (shared audio/peaks symlinks), headless render |
| `pipeline` | Cached stages with on-disk manifest and config-driven default stages |
| `cli` | Typer app `tk` |

Presets live in `presets/{drums,harmony,effects,prompts}/`; examples in `examples/`; docs in
`docs/`. See `docs/api/README.md`, `docs/algorithms/README.md` and
`docs/guides/development.md`.

## Development

```sh
uv sync
uv run pytest
uv run ruff check src tests
uv run ruff format src tests
uv run tk --help
```

## Known limitations

- Ardour integration is inspection, session copy and `ardour9-export` rendering; source
  sessions are never edited and session copy only rewrites the new session's name, UUID and
  audio-search path (no track/region/layout editing).
- Mozart provider targets the documented REST flow used by the companion project; no official
  status endpoint, so `get_status` uses the local job store or a one-shot wait probe.
- Vocal high-intensity/breath regions, sample instrument classification and key estimates are
  heuristics — confirm with listening.
- `lufs` falls back to RMS dB for clips shorter than 0.4 s or silent audio; mastering is one
  normalize-then-limit pass.
