# Architecture overview

`toikhoi-kit` separates **decisions** (song-specific configuration and scripts living in a
music project) from **capabilities** (reusable, tested algorithms in this SDK).

```
music project (songs, vocals, lyrics, session files)
        │  imports / CLI
        ▼
toikhoi-kit
  core        AudioBuffer, TempoMap, Timebase, Pydantic models
  audio       buffer helpers (re-exported core)
  dsp         filters, dynamics, effects, chains, detection
  analysis    tempo, onsets, key, spectral features, energy
  vocal       VocalAnalyzer / VocalReport
  lyrics      AudioShake transcription cache, normalized lyrics and arrangement context
  infrastructure SQLite cache defaults and runtime secret lookup
  theory      HarmonyEngine, chord parsing, bassline and voicings
  midi        Note, MidiClip, SMF read/write
  rhythm      DrumPattern, YAML preset library
  synthesis   ADSR, oscillators, drum hits, deterministic rendering
  samples     Sample ingest/chop/validation, SampleRegistry, Slip Sound MCP client
  arrangement Song/Section -> ArrangementIR (DAW-agnostic)
  mixing      gain staging, sidechain ducking, automation, track mixdown
  mastering   LUFS, true peak, limiting, mastering QC report
  providers   MusicProvider protocol, JobStore, Mozart AI, LocalProvider
  daw.ardour  session inspection, plugin XML add/remove, copy + headless ardour9-export render
  pipeline    staged execution with per-stage cache manifest
  cli         Typer app (`tk`)
```

## Rules

- Core types never import DAW, provider or CLI code.
- `arrangement` produces an `ArrangementIR`; DAW adapters translate IR to a target format.
- `providers` persists jobs and never stores API keys.
- Every audio operation is non-destructive and returns a new `AudioBuffer`.
- Presets are configuration only; no song names, paths or song-specific constants live in
  the SDK.

## Pipeline caching

Stages declare `depends_on` and `config_keys`. The cache key is a SHA-256 of the stage's
selected config, the pipeline seed and upstream stage keys. Editing a bass pattern leaves a
vocal-analysis stage cached; changing a stage's upstream input invalidates it.
