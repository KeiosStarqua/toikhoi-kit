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
- `tk daw ardour copy <src> <dst> [--json]` creates a new session directory (e.g. `v6` ->
  `v7`): rewrites the new XML name, UUID and `audio-search-path`; symlinks interchange audio
  and `peaks` to the source; copies MIDI files and `instant.xml`/`rus.xml`; refuses existing
  destination and cleans up on validation failure. Audio is shared, so editing files in the
  shared audio directory affects the source session too.
- `tk daw ardour render <session> --out mix.wav [--bits 24] [--dry-run]` invokes
  `ardour9-export -b <bits> -o <out> <session-dir> <session-name>`.
- The adapter never edits the source session XML; session copy writes only the new `.ardour`
  file. Other session changes belong to project-specific Lua/XML workflows.

## Agent skills

```sh
tk --skills                      # print every bundled skill (Markdown) and exit
tk skills list [--json]
tk skills show <name>
tk skills install                # bunx skills add ... (prefers bunx; falls back to npx)
tk skills install --dry-run --skill 'tk-*' --agent opencode --force --json
```

`tk skills install` runs the `skills` CLI in the project directory (`--cwd`, default cwd)
with `add <bundled-skills-dir> --project --skill <name|glob> -y --copy --no-gitignore`,
forwarding `--force`, `--agent` and `--json`. It prefers `bunx` and falls back to
`npx -y skills` when `bunx` is unavailable; `--runtime bunx|npx` forces one. Installed
skills go to `.agents/skills/<name>/SKILL.md` with `skills-lock.json`, so they can be
updated/removed with the same skills CLI. The SDK never writes outside the chosen project
directory.

## Heavy jobs

Long renders, model runs and bulk generation should run through the caller's job scheduler
(e.g. pueue) rather than inside the SDK. Library calls are synchronous and deterministic.
