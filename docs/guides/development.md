# Development guide

```sh
uv sync                 # creates .venv with dev tools
uv run pytest           # full test suite
uv run ruff check src tests
uv run tk --help
```

CI/CD lives in `.github/workflows/`: `ci.yml` runs ruff check/format, mypy, the full pytest
suite and `uv build` on every push/PR; `release.yml` runs verify, builds sdist/wheel, publishes
to PyPI via trusted publishing (environment `pypi`) and creates a GitHub Release on `v*` tags.
Full/heavy tests are verified on GitHub Actions, not the laptop; locally run only targeted test
files for the area you changed (`uv run pytest tests/test_<area>*.py`).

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

- `tk daw ardour open <session-dir|file.ardour|name> [--dry-run] [--json]` resolves an existing
  path first, otherwise a registered project name; resolves the session's `.ardour` file
  (including a single differently named file) and launches `ardour9 <file.ardour>` detached;
  `--dry-run` prints the command without launching. A successful launch auto-registers the
  project under its session XML name so it can be opened by bare name from any folder.
- `tk daw ardour register <session-dir|file.ardour> [--name NAME] [--force] [--json]` registers
  (or with `--force` replaces) a project explicitly; `tk daw ardour project list [--json]`
  lists registered projects. The registry is JSON at
  `$XDG_CONFIG_HOME/toikhoi-kit/ardour-projects.json` (default
  `~/.config/toikhoi-kit/ardour-projects.json`), keyed by name (default: session XML name).
  Registered names also work with session inspect/check/render/copy and track/region/plugin/
  automation commands when the path does not exist locally.
- `tk daw ardour session inspect <session-dir|file.ardour> [--json]` reads session XML only.
- `tk daw ardour session check <session-dir|file.ardour> [--json]` reports structural issues.
- `tk daw ardour session copy <src> <dst> [--name NAME] [--json]` creates a new session
  directory (e.g. `v6` -> `v7`): rewrites the new XML name, UUID and `audio-search-path`;
  symlinks interchange audio and `peaks` to the source; copies MIDI files and
  `instant.xml`/`rus.xml`; refuses existing destination and cleans up on validation failure.
  `--name` overrides the session/project name (defaults to the destination folder name), so
  folder `v7` can hold `my-song-v7.ardour` and `interchange/my-song-v7/`. Audio is shared,
  so editing files in the shared audio directory affects the source session too.
- `tk daw ardour session render <session> --out mix.wav [--bits 24] [--dry-run]` invokes
  `ardour9-export -b <bits> -o <out> <session-dir> <session-name>`.
- `tk daw ardour osc enable|disable|status [--config PATH] [--dry-run] [--json]` toggles the
  `Open Sound Control (OSC)` control protocol in Ardour's user config
  (`~/.config/ardour9/config` or `$XDG_CONFIG_HOME/ardour9/config`) without touching other
  settings; stop Ardour first (the commands refuse while `ardour9` runs unless `--force`, since
  Ardour overwrites its config on exit). Restart Ardour after enabling.
- `tk daw ardour plugin path add <folder> [--type vst3|vst|lxvst] [--json]` appends a folder
  to `plugin-path-vst3` (default), `plugin-path-vst` or `plugin-path-lxvst` in Ardour's user
  config (`~/.config/ardour9/config` or `$XDG_CONFIG_HOME/ardour9/config`), idempotently;
  other entries and config settings are preserved.
- `tk daw ardour plugin add <session> --track TRACK --plugin KEY [--name NAME]
  [--param SYMBOL=VALUE]... [--active/--inactive] [--replace] [--json]` inserts a supported
  LV2 plugin into the session XML (`lsp-parametric-eq`, `lsp-compressor`, `lsp-deesser`,
  `airwindows-consolidated`, `lsp-limiter`). Parameters may use port symbols, display names
  or port indices; `dB` values (e.g. `al=-21dB`, `th=-1dB`) convert to linear amplitude.
  Ids are allocated above existing ids and `id-counter` is updated; processors are placed
  before meter/main-outs. Same-name plugins need `--replace` (replaced in place).
  `tk daw ardour plugin remove <session> PLUGIN --track TRACK [--json]` removes a processor
  by display name or id. Stop Ardour before editing session XML.
- `tk daw ardour track|region|plugin|automation list|inspect ...` exposes read-only session
  inspection helpers; `tk daw ardour plugin list <session>` lists inserted processors, while
  `plugin add|remove` are the XML write commands.
- The adapter never edits source audio; session copy writes only the new `.ardour` file,
  plugin add/remove edits the named session XML atomically, and alignment edits use the
  `.toikhoi/alignment` transaction/backup workflow. Other session changes belong to
  project-specific Lua/XML workflows.
- `tk daw ardour session open` is an alias of `tk daw ardour open`.
- Legacy direct aliases `tk daw ardour inspect|copy|render` and `tk qc session` remain during
  migration.

## Agent skills

```sh
tk --skills                      # print every bundled skill (Markdown) and exit
tk skill list [--json]
tk skill show <name>
tk skill install                 # bunx skills add ... (prefers bunx; falls back to npx)
tk skill install --dry-run --skill 'tk-*' --agent opencode --force --json
```

`tk skill install` runs the `skills` CLI in the project directory (`--cwd`, default cwd)
with `add <bundled-skills-dir> --project --skill <name|glob> -y --copy --no-gitignore`,
forwarding `--force`, `--agent` and `--json`. It prefers `bunx` and falls back to
`npx -y skills` when `bunx` is unavailable; `--runtime bunx|npx` forces one. Installed
skills go to `.agents/skills/<name>/SKILL.md` with `skills-lock.json`, so they can be
updated/removed with the same skills CLI. The SDK never writes outside the chosen project
directory. Legacy `tk skills ...` aliases remain during migration.

## CLI output and exit codes

- Output defaults to a short human view on a TTY and a JSON envelope when stdout is piped;
  `--format json|text` and `--json` override it.
- Envelope keys: `schema_version` (`"1.0"`), `command`, `status` (`ok`/`failed`), `data`,
  `warnings`, `artifacts`. Errors are written to stderr as JSON with an `error` object in
  JSON mode.
- Exit codes: `0` ok, `1` execution error, `2` bad arguments, `3` resource not found,
  `4` validation/quality check failed, `5` provider failed, `6` external dependency missing.
- Deprecated alias commands keep their old argument/output/exit-code behavior during
  migration (`arrange`, `qc`, `skills`, `generate sample`, `daw ardour inspect|copy|render`,
  `rhythm list|generate`, `sample ingest|validate`, `vocal phrases|pitch|intensity`,
  `dsp spectrogram`).

## Performance benchmarks

```sh
uv run python benchmarks/benchmark_cli.py          # startup latency and peak RSS
uv run python benchmarks/benchmark_cli.py --check  # fail if v0.2 targets are exceeded
uv run python benchmarks/benchmark_dsp.py          # DSP throughput in x realtime
```

Startup targets: `tk --version` < 50 ms, `tk --help` < 100 ms, CLI peak RSS < 35 MB.
`tk` defaults numerical library thread env vars (`OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`,
`MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS`, `VECLIB_MAXIMUM_THREADS`) to `1` unless already set;
override them in the environment when a job needs more parallel numeric threads.

## Heavy jobs

Long renders, model runs and bulk generation should run through the caller's job scheduler
(e.g. pueue) rather than inside the SDK. Library calls are synchronous and deterministic.
