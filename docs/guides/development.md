# Development guide

```sh
uv sync                 # creates .venv with dev tools
uv run pytest           # full test suite
uv run ruff check src tests
uv run tk --help
```

The SDK is song-agnostic. Keep song names, paths, BPMs, keys and session names in the music
project that depends on `toikhoi-kit`:

```sh
# inside a music project
uv add --editable ../toikhoi-kit
```

## Pipeline configs

A pipeline YAML can include any subset of:

```yaml
seed: 42
bpm: 120
key: C major
vocal: audio/vocals/vocal.wav      # relative to the config file
chords: [C, G, Am, F]
drums:
  preset: bedroom_pop
  bars: 2
  out: renders/drums.wav          # relative to workdir
arrangement: arrangement.yaml
mix: renders/mix.wav
```

Each stage caches by its own relevant config keys plus upstream keys in
`<workdir>/.toikhoi/manifest.json`. Editing an unrelated section only reruns affected stages.
Use `tk pipeline run pipeline.yaml --only rhythm.render --force` for targeted rebuilds.

## Ardour

- `tk daw ardour inspect <session-dir|file.ardour> [--json]` reads session XML only.
- `tk daw ardour render <session> --out mix.wav [--bits 24] [--dry-run]` invokes
  `ardour9-export -b <bits> -o <out> <session-dir> <session-name>`.
- The adapter never edits `.ardour` XML; session changes belong to project-specific Lua/XML
  workflows.

## Heavy jobs

Long renders, model runs and bulk generation should run through the caller's job scheduler
(e.g. pueue) rather than inside the SDK. Library calls are synchronous and deterministic.
