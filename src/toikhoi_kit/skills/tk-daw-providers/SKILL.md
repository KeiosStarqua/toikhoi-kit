---
name: tk-daw-providers
description: "Integrate toikhoi-kit (tk CLI / toikhoi_kit SDK) with music generation providers and DAWs: Mozart AI provider with dry-run, retries, job persistence and downloads; deterministic LocalProvider; Ardour session inspection, GUI opening with ardour9 and headless ardour9-export rendering. Use for Mozart generation, provider jobs, Ardour sessions, or rendering."
---

# DAW and providers with toikhoi-kit

## Music generation providers

Provider protocol: `capabilities()`, `generate(request)`, `get_status(job_id)`, `wait(job_id)`,
`download(job, out_path, fmt)`. `MusicRequest` fields: `prompt` (required), `instrument`,
`bpm`, `key`, `bars`, `style`, `duration_seconds` (extra provider fields such as `lyrics`,
`instrumental`, `title` are passed through when whitelisted).

### Mozart AI

Requires `MOZART_API_KEY` in the environment or a `.env` in the working directory;
`MOZART_API_BASE_URL` overrides the default base URL. **Credits are charged** — always
`--dry-run` first.

```sh
tk sample generate --provider mozart --prompt "warm Rhodes loop" \
  --instrument rhodes --bpm 134 --key "Db major" --bars 8 --dry-run
tk sample generate --provider mozart --prompt "warm Rhodes loop" \
  --instrument rhodes --bpm 134 --key "Db major" --bars 8 --out-dir generated --audio-format wav
```

```python
from toikhoi_kit.core import MusicRequest
from toikhoi_kit.providers import MozartProvider, ProviderError

provider = MozartProvider.from_env()
request = MusicRequest(
    prompt="warm Rhodes loop", instrument="rhodes", bpm=134, key="Db major", bars=8
)
estimate = provider.estimate(request)  # check credits/balance; spends nothing
job = provider.generate(request)  # POST /songs; persisted in JobStore
paths = provider.wait_and_download(job, "generated/", fmt="wav", timeout=900)
```

Behavior and limits:

- Submission retries 429/500/503/network errors with the **same idempotency key**; respect
  `Retry-After` / `retry_after_seconds` and the deadline.
- If interrupted, keep the job id and resume (`request` extra `resume_job_id` or
  `MOZART_JOB_ID`) rather than resubmitting and paying again.
- `generate(request, dry_run=True)` returns a terminal synthetic job carrying `estimate` and
  submits nothing.
- There is no documented GET status endpoint: `get_status` returns the `JobStore` entry or
  performs one short wait probe. `wait_and_download` raises `ProviderError` with `job_id`
  preserved on failure/timeout; the failed job remains in the store.
- `JobStore` writes JSON atomically and strips secret fields; never write API keys into job
  files or prompts.
- Request fields are appended to the prompt deterministically (`instrument: ...; style: ...;
  bpm: ...; key: ...; bars: ...`).

### LocalProvider (offline)

```sh
tk sample generate --provider local --prompt "test" --bpm 120 --key "C major" \
  --bars 1 --out-dir generated
```

Legacy `tk generate sample` alias remains during migration.

Deterministic 48 kHz stereo major-triad sine chord from `bpm`/`bars`/`key`; WAV only; capped
at 120 s. Use it to test pipelines or CLI flows without network/credits.

## Ardour adapter

The adapter inspects sessions, edits plugin processor chains in the session XML
(`plugin add|remove` for supported LV2 plugins), copies sessions to new versioned
directories, and renders. Track/region edits stay in the project's own Lua/XML scripts.

```sh
tk daw ardour open path/to/session_dir --dry-run          # resolves .ardour, prints ardour9 command
tk daw ardour open path/to/session_dir                    # launches ardour9, auto-registers by session name
tk daw ardour register v1 --name kham-pha-v1              # explicit registry entry (any folder)
tk daw ardour open kham-pha-v1                            # resolves registered project from anywhere
tk daw ardour project list --json                         # list registered Ardour projects
tk daw ardour session inspect path/to/session_dir --json  # or path/to/name.ardour
tk daw ardour session check path/to/session_dir
tk daw ardour session copy v6 v7                         # new session dir; refuses existing dst
tk daw ardour session copy v6 v7 --name my-song-v7       # project name differs from folder
tk daw ardour session render path/to/session_dir --out renders/mix.wav --bits 24 --dry-run
tk daw ardour session render path/to/session_dir --out renders/mix.wav --bits 24
tk daw ardour track list path/to/session_dir
tk daw ardour track inspect path/to/session_dir Drums
tk daw ardour region list path/to/session_dir --track Drums
tk daw ardour region inspect path/to/session_dir loop_a
tk daw ardour plugin list path/to/session_dir --track Drums
tk daw ardour plugin add path/to/session_dir --track Raw --plugin lsp-compressor --param al=-21dB --json
tk daw ardour plugin remove path/to/session_dir "LSP Compressor" --track Raw --json
tk daw ardour plugin path add path/to/plugins --type vst3  # updates ~/.config/ardour9/config
tk daw ardour automation list path/to/session_dir --track Drums --parameter gain
```

Legacy direct aliases `tk daw ardour inspect|copy|render` and `tk qc session` remain during
migration.

`copy` creates a new session directory from the source XML: new session name (from `--name` or
the destination folder name), fresh UUID and rewritten `audio-search-path`; interchange
`audiofiles` and `peaks` are relative symlinks into the source session (so audio edits affect
both), MIDI files are copied, and validation fails cleanly if any referenced source is
unresolved. Source sessions are never modified.

```python
from toikhoi_kit.daw.ardour import ArdourSession, copy_session, open_session, render_session

session = ArdourSession("v6")  # directory with v6.ardour (or single differently named .ardour)
print(open_session(session, dry_run=True))  # ['/path/ardour9', '.../v6.ardour']
open_session(session)  # detached GUI launch: ardour9 <file.ardour>
info = session.inspect()  # name, bpm, sample_rate, tracks, markers, summary
tracks = session.tracks()
regions = session.regions(track="Drums")
markers = session.markers()  # user marks + section ranges
plugins = session.plugins(track="Vocal")
new_xml = copy_session("v6", "v7")  # returns v7/v7.ardour
new_xml = copy_session("v6", "v7", name="my-song-v7")  # returns v7/my-song-v7.ardour
print(render_session("v7", "renders/v7.wav", bits=24))  # runs ardour9-export
```

Key facts:

- BPM read from `<TempoMap>/<Tempos>/<Tempo@npm|enpm>`; sample rate from `Session@sample-rate`;
  superclocks are 282,240,000/s (5,880 per sample at 48 kHz); beat-domain `b` times assume
  1920 ticks per quarter.
- `open_session` resolves the session directory (including a differently named single
  `.ardour` file) or direct `.ardour` path and runs `ardour9 <file.ardour>` detached;
  `dry_run=True` returns the command list without launching. CLI accepts directory, file or
  registered project name: `tk daw ardour open <path|name> [--dry-run] [--json]` (also
  `tk daw ardour session open`). Successful opens auto-register in
  `$XDG_CONFIG_HOME/toikhoi-kit/ardour-projects.json` keyed by session XML name; explicit
  `tk daw ardour register <path> [--name NAME] [--force]` and `tk daw ardour project list`
  manage the registry, and existing paths take precedence over registry names.
- `render_session` runs `ardour9-export -b <bits> -o <out> <session_dir> <session_name>` with
  bits in (16, 24, 32). `dry_run=True` returns the command list instead of running.
- `RenderError` includes command/returncode/stdout/stderr; exit 0 does not independently
  verify the output file — check the file and QC it (`tk master check` / `tk audio check`).
- The adapter does not check whether referenced audio files exist; missing source audio still
  fails or degrades in Ardour, so verify session files separately.

## Rules

- Never print or commit API keys; rely on environment/`.env` from the project.
- Dry-run Mozart before spending credits; keep every job id and output path.
- Render to new files, never over an approved bounce; report QC numbers after rendering.
