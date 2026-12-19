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
| analysis | `analysis/*` | `tempo`, `analyze`, `onset_times`, `energy_curve`, spectral features, `estimate_key`, `waveform_report`, `scan_waveforms`, `analyze_mic_benchmark`, `write_mic_benchmark_report`, `DEFAULT_MIC_TIMELINE`, `MIC_SCORE_WEIGHTS` |
| vocal | `vocal/*`, `vocal/alignment/*` | `VocalAnalyzer`, `VocalReport`; `analyze_alignment`, `estimate_phase`, `estimate_drift`, `AlignmentReport`; `AlignmentConfig`, `extract_vocal_anchors`, `match_anchors_to_grid`, `fit_grid_to_vocal`, `create_alignment_plan`, `apply_correction_plan`, `validate_corrected_audio` |
| theory | `theory/*` | `HarmonyEngine`, `ProgressionReport`, `Chord` |
| midi | `midi/*` | `Note`, `write_midi`, `read_midi`, `MidiClip` |
| rhythm | `rhythm/*`, `presets/drums/*` | `DrumPattern`, `load_preset`, `list_presets`, `render_pattern` |
| synthesis | `synthesis/*` | `adsr`, oscillators, `drum_hit`, `render_drum_pattern` |
| samples | `samples/*` | `Sample`, `SampleRegistry`, `SlipSoundClient`/`SlipSoundConnection`, `load_connection`, `install_opencode_mcp` |
| web | `web/*` | `SiteManifest`, `SiteSection`, `AudioTrack`, `Credit`, `LyricLine`, `LyricWord`, `ProductionNote`, `SocialLink`, `CompareRegion`, `load_site_manifest`, `save_site_manifest`, `add_section_audio`, `update_site`, `build_site`, `SiteBuildResult`, `publish_site`, `PublishResult`, `HostedSite`, `HostedSiteList`, `list_sites`, `HereNowError`, `collect_site_files`, `resolve_api_key` |
| lyrics | `lyrics/*`, `infrastructure/*` | `LyricsArtifact`, `LyricLine`, `LyricWord`, `transcribe_audio`, `normalize_raw`, `validate_artifact`, `build_context`, exporters |
| packs | `packs/*` | `PackManifest`, `PackMeta`, `CollectionFile`, `Asset`, `PackValidator`, `load_pack`, `PackRegistry`, `RegisteredPack`, `FreshnessMode`, `PackCompiler`, `CompileResult`, `Catalog`, `AssetResolver`, `SearchQuery`, `SearchResult`, `SearchHit`, `PackDiagnostic`, `PackValidationError`, `PackConflictError`, `PackNotFoundError`, `StaleCatalogError`, `cache_dir`, `config_dir`, `share_dir`, `redact_url`, `resolve_source`, `source_cache_dir` |
| arrangement | `arrangement/*` | `Song`, `Section`, `load_song`, `save_song`, `diff_arrangements` |
| mixing | `mixing/*` | `gain_stage`, `sidechain_duck`, `apply_automation`, `mix_tracks` |
| mastering | `mastering/*` | `lufs`, `normalize_loudness`, `limit_peak`, `master`, `analyze_master` |
| providers | `providers/*` | `MusicProvider` protocol, `MozartProvider`, `ProviderError`, `LocalProvider` |
| audioshake | `audioshake/*` | `run_sources`, `list_models`, `list_tasks`, `collect_sources`, `output_dirs`, `resolve_credentials`, `AudioShakeServiceError`; CLI `tk audioshake run|models|tasks list|auth` |
| daw/ardour | `daw/ardour/*` | `ArdourSession` inspect/render/create, `open_session` (ardour9 GUI), `ArdourProjectRegistry`, `track_*`, `region_*`, `plugin_*`, `SUPPORTED_PLUGINS`/`PluginSpec`, `add_plugin`/`remove_plugin`, `add_plugin_path`/`ardour_config_path`, automation helpers; `read_tempo_map`, `generate_session_grid`, `resolve_track_regions`, `render_track_analysis_buffer`, `analyze_track_alignment`, `inspect_grid`, `apply_track_alignment`, `check_track_alignment`, `run_track_alignment`, `create_session_backup`, `stage_alignment_operations`, `commit_alignment_transaction`, `restore_alignment_backup`; `ArdourOSCClient`, `encode_osc_message`, `decode_osc_message`, `OscConfigResult`, `osc_config_status`, `set_osc_config`, `ardour_is_running` |
| pipeline | `pipeline/*` | `Pipeline`, `PipelineStage`, stage cache, `run_pipeline` |
| skills | `skills/*` | bundled Markdown skills, `list_skills`, `get_skill`, `install_command`, `run_install` |
| cli | `cli/*`, `cli/commands/*` | Typer `app` exposing standardized `tk <domain>` subcommands, JSON envelope, exit codes and deprecated aliases |

### CLI contracts (`cli/`)

Layout: `app.py` (root Typer app, version/doctor), `context.py` (error mapping, audio I/O, config
helpers), `options.py` (shared Annotated options), `output.py` (`CommandResult` envelope/human
renderer), `errors.py` (`ExitCode`, `CLIError`, path checks), `aliases.py` (hidden deprecated
commands), and `commands/<domain>.py` per CLI domain (audio, dsp, vocal + vocal_lyrics, harmony, rhythm, midi,
sample + sample_assets, pack, catalog, schema, synth, arrangement, mix, master, daw, pipeline, web, skill, slip-sound). `cli/__init__.py` exposes the
console entry point `main` (`toikhoi_kit.cli:main`) with a no-Typer `--version` fast path and a
lazy `app` attribute; `app.py` loads domain and alias command modules on first dispatch.

- Startup contract: `tk --version` imports only `toikhoi_kit.__version__`; `tk --help` and
  domain `--help` must not import audio/DSP stacks; core package exports, `AudioBuffer` heavy
  deps (soundfile/soxr/pyloudnorm/scipy) and command SDK imports stay lazy until a command uses
  them. Add new command modules to `app.py`'s lazy registry instead of importing them eagerly;
  keep SDK imports inside command/implementation bodies (or `TYPE_CHECKING`) so domain `--help`
  stays light. `cli.main` defaults `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`,
  `MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS` and `VECLIB_MAXIMUM_THREADS` to `1` with
  `os.environ.setdefault` before importing numerical libraries; user env values override.

- Command shape: `tk <domain> [resource] <action> [arguments] [options]`; domains are nouns,
  actions are verbs, names/flags are `kebab-case`, unit-bearing flags include units
  (`--attack-ms`, `--frequency-hz`, `--threshold-db`, `--start-sec`).
- CLI modules orchestrate SDK calls only; DSP algorithms and music business logic live in the
  domain modules. Chain/automation YAML parsing maps config to existing SDK effect classes/points.
- Output: TTY stdout gets the short human view; piped stdout gets JSON automatically;
  `--format json|text` and `--json` override it. JSON envelope (schema `1.0`):
  `{schema_version, command, status, data, warnings, artifacts}`; errors in JSON mode go to
  stderr with an `error` object. Commands return `CommandResult(data, human, ...)` and call
  `context.run_command(...)` — never print Rich tables/colors/progress into JSON output.
- Exit codes (`errors.ExitCode`): 0 ok, 1 execution error, 2 bad arguments, 3 resource not found,
  4 validation/quality check failed, 5 provider failed, 6 external dependency missing.
- Validation/quality commands emit `status: "failed"` on stdout with exit code 4; `--dry-run`
  prints the plan without executing; output writes refuse overwriting the input path in place
  unless `--force`.
- Deprecated aliases in `aliases.py` and `commands/*.py` (`arrange`, `qc`, `skills`,
  `generate sample`, `daw ardour inspect|copy|render`, `rhythm list|generate`,
  `sample ingest|validate`, `vocal phrases|pitch|intensity`, `dsp spectrogram`) keep the old raw
  payload, human output and exit code (legacy=1) via `CommandResult.legacy_data/legacy_human`
  and `run_command(..., legacy=True)`. New work uses the standardized domain commands.
- `tk skill show` and `--skills` always print raw Markdown; `tk skill install` delegates to the
  skills CLI and forwards `--json` there.
- Tests patch `toikhoi_kit.cli.output._stdout_is_tty` for the human view; contract tests live in
  `tests/test_cli.py` and `tests/test_cli_domains.py`.

### Slip Sound MCP (`samples/slip_sound.py`, `cli/commands/slip_sound.py`)

- Connection URL and bearer token are read at runtime from the running app's
  `mcp-connection.json` (Electron or Rune; explicit `--connection`/`SLIP_SOUND_MCP_CONNECTION`
  overrides). Never hardcode, print or commit the token.
- The client sends MCP `initialize` (capturing `mcp-session-id` when present), adapts tool
  arguments from `tools/list` schemas (Electron `query`/`favoriteOnly`/`maxDuration` vs Rune
  `filename`/`favorite`/`max_duration`, `page`/`pageSize` vs `limit`/`offset`), and parses JSON
  or SSE responses.
- `tk slip-sound install` probes the live server, merges `mcp.servers.slip-sound` (`type:
  remote`) into `.opencode/opencode.json` (or existing `.opencode/opencode.jsonc`), and adds
  the file to the project's `.gitignore` in git repos. Tokens rotate per app launch, so
  reinstall after a Slip Sound restart. Tests use `httpx.MockTransport`; no real HTTP.

### Studio Noir release sites + here.now hosting (`web/`, `cli/commands/web.py`)

- `tk web build <manifest.yaml> [-o DIR] [--force]` renders the bundled **Studio Noir** static
  music release platform (`web/template.py` injects manifest JSON into the checked-in
  single-file Vue 3 + Tailwind app `web/studio_template.html`) into `DIR/index.html`, `audio/`
  and optional `assets/artwork.*`. Frontend source and build workflow live in `web/studio-noir/`
  (see `web/AGENTS.md`); never hand-edit `studio_template.html`.
- Features: persistent global audio player (single `HTMLAudioElement` cache behind route
  changes, interactive canvas waveform seek, queue, prev/next, shuffle/repeat, volume/mute,
  Media Session API, loading/buffering/error/retry), mobile mini player + full-screen Now
  Playing overlay with swipe-down dismiss, dark/light Studio Noir tokens, artwork-derived
  accent extraction, localStorage library (favorites, recently played, theme, player prefs),
  synced clickable lyrics, credits, production notes, A/B version comparison preserving
  playhead when switching sides, loudness level-matching, loop regions, blind mode and
  version changelog. Hash routes: `#/`, `#/releases`, `#/release/<id>`, `.../compare`,
  `.../lyrics`, `.../credits`, `.../notes`, `#/library`, `#/about` (no backend, no rewrites).
- Manifest shape (extra keys rejected): one release is either a legacy single-release
  manifest (top-level release fields + `sections`) or a multi-release site (`releases:
  list[ReleaseManifest]` + top-level site `title`, optional `eyebrow`, `subtitle`, `meta`,
  `footer`, `lang`); mixing top-level `sections` and `releases` is rejected. Site-level
  per-artist customisation: `brand` (fallback: first release artist), `brand_mark` (fallback:
  brand's first letter), `eyebrow` (brand tagline under the name), `subtitle` (About-page
  tagline), `about` (About bio), `about_note` (About secondary note), `highlights` (About
  feature chips), `accent` (default accent fallback), `footer` (sidebar footer) and
  `custom_css` (CSS file path read at build time and inlined as
  `<style id="site-custom-css">` for full theme overrides); `template.py` emits these in
  `site`, rewrites `<html lang>` and `<title>` (native escaping), and the frontend renders
  brand/mark/tagline/footer/About overrides. Release fields:
  `title`, `artist` (default `ToiKhoi`), `release_id`, `artwork` (relative file copied to
  `assets/artwork.<ext>` single release or `assets/<release_id>-artwork.<ext>` multi, or
  http(s)/data URL), `accent`, `subtitle`, `release_type`, `year`, `release_date`, `bpm`,
  `key`, `duration`, `story`, `credits` (`role`/`name`), `lyrics` (`text`, optional
  `start_ms`/`end_ms`, optional `words`), `notes` (`title`/`date`/`body`), `links`
  (`label`/`url`), `regions` (`id`/`label`/`start_sec`/`end_sec`), and `sections` (versions).
  Each section maps to a version: `id`, `title`, optional `subtitle`, `description`, `badge`,
  `featured`, `chips`, `empty_note`, `changelog`, `loudness_lufs`, `released`, `duration`, and
  `audio` tracks (`label`, exactly one of `file`/`url`, optional `note`, `kind`, `peaks`). The
  first audio track with a resolved source is the version's primary playback source; all
  audio files are still copied under `audio/` (multi-release filenames are prefixed with
  `<release_id>-`). Release ids derive from `release_id` or a slug of `title` and must be
  unique.
- `tk web release add <manifest> <release_id> --title T ...` registers a new song/release;
  a legacy single-release manifest is converted to multi-release automatically (existing
  release becomes the first `releases` entry, top-level site metadata is preserved). Options:
  `--artist`, `--type`, `--year`, `--release-date`, `--bpm`, `--key`, `--duration`,
  `--subtitle`, `--story`, `--artwork`, `--accent`, repeatable `--credit "Role=Name"` and
  `--link "Label=URL"`. Saves the manifest atomically; if `--out` is given or a sibling
  `site/index.html` exists it rebuilds the static site (never auto-publishes).
- `tk web site set <manifest> [--brand T] [--brand-mark T] [--eyebrow T] [--subtitle T]
  [--about T] [--about-note T] [--highlight T ...] [--accent HEX] [--footer T] [--lang CODE]
  [--css PATH] [--out DIR] [--dry-run]` updates per-artist site branding/template settings
  via `update_site` (empty string clears optional fields; repeatable `--highlight` replaces
  the list; `--css` stores a manifest-relative CSS path). Saves atomically and conditionally
  rebuilds like `release add`; never auto-publishes.
- `tk web version add <manifest> <release_id> <version_id> --title T [--audio SPEC ...]`
  registers a version under a release; options include `--featured` (clears previous
  featured flags), `--badge`, `--subtitle`, `--description`, repeatable `--chip` and
  `--changelog`, `--loudness-lufs`, `--released`, `--duration`, `--out`. Audio specs follow
  `add-audio` (relative to CWD, stored relative to manifest dir). Saves and conditionally
  rebuilds like `release add`; `--dry-run` mutates nothing.
- `tk web add-audio <manifest> --section-id ID --audio [KIND:]LABEL=PATH ... [--title T] ...`
  (plus optional `--release-id` for multi-release manifests) appends tracks to an existing
  section or creates a new one, writes the manifest via
  `save_site_manifest`, rebuilds into `<out>` or sibling `site/` and republishes incrementally to
  the slug inferred from the site's single publish state (or `--slug`). here.now still creates a
  new Site version per publish; unchanged files are hash-skipped. `--dry-run` mutates nothing.
- `tk web list [--scope-all] [--account WORKSPACE] [--folder NAME] [--limit 1-100] [--json]`
  lists here.now Sites in the authenticated account via `GET /api/v1/publishes` (paginated
  client-side with `nextCursor`; API key required, resolved like publish). `--scope-all` maps to
  `scope=all` (personal + shared + joined workspace Sites) and cannot be combined with
  `--account`/`--folder`; `--folder` filters by dashboard folder name/id (or `none`); `--account`
  selects a workspace via `X-HereNow-Account`. JSON `data` is `{sites, count, next_cursor,
  scope, auth_mode, account, base_url}`; each site row carries slug/siteUrl/status/version ids/
  folder/primaryUrl/ownership/workspace/display fields plus `custom_urls` (custom-domain mounts
  discovered best-effort from `GET /api/v1/domains`, including path mounts like
  `https://here.taquangkhoi.com/tma/`). `primary_url` is enriched from
  `GET /api/v1/publish/{slug}/primary-domain` when the Site has a custom mount; the human view
  shows the primary/custom URL first and the here.now slug URL underneath. `web/herenow.py`
  owns the API client (`list_sites`, `HostedSite`, `HostedSiteList`).
- `tk web publish <site-dir|manifest.yaml> [--slug SLUG] [--overwrite] [--dry-run] ...` uploads
  via the here.now three-step API (`POST/PUT /api/v1/publish`, presigned uploads, finalize with
  `finalize_in_flight` retries). Passing a manifest builds into `<out>` or sibling `site/` first.
  API key resolution: explicit `--api-key` > `HERENOW_API_KEY` > `~/.herenow/credentials`;
  non-here.now base URLs require explicit override; keys are never sent to presigned upload
  URLs. State (claim token, live version, path) lives in `<site>/.herenow/state.json`;
  `.git`, `__pycache__`, `.DS_Store`, `.herenow/{state,fork-meta,credentials}` and `.env*`
  (except example/sample/template) are never published. `web/herenow.py` owns the HTTP client,
  `web/site.py` owns manifest/build, `web/template.py` owns payload mapping/injection, CLI stays
  thin and lazy. Tests: `tests/test_web.py` (mock `httpx.MockTransport`; no real network).

### Lyrics engine (`lyrics/`, `cli/commands/vocal_lyrics.py`)

- `tk vocal lyrics` exposes the MVP commands `transcribe`, `show`, `words`, `lines`, `context`,
  plus `auth login | set-key | whoami | logout`. `tk vocal transcribe` is the top-level alias for
  `vocal lyrics transcribe`. Query commands read the SQLite cache/artifact only and never call a
  provider.
- Lyrics providers are `audioshake` (default; models `alignment` / `transcription`) and `local`
  (default model `acestep-transcriber`, alias for HF repo `ACE-Music/acestep-transcriber`). Use
  `--device auto|cpu|cuda|cuda:0` and `--compute-type auto|bfloat16|float16|float32` for local
  runs. The local provider runs inference synchronously inside `create_task`, persists raw JSON
  under `<storage>/.local-tasks/`, lazy-imports `torch`/`transformers` only at inference time,
  and parses ACE-Step's Markdown (`# Languages`, `# Lyrics`, section tags) into raw line records.
  ACE-Step output has no timestamps; missing timestamps stay `None`. `torch`/`transformers` are
  not base dependencies yet, so missing imports surface as a `LyricsProviderError` with install
  guidance.
- AudioShake credential precedence: explicit key > `AUDIOSHAKE_API_KEY` > Kit stored key in
  `$XDG_CONFIG_HOME/toikhoi-kit/credentials.json` (`--credentials` env
  `TOIKHOI_KIT_CREDENTIALS` override, mode 600) > SDK cached login session
  (`~/.audioshake/credentials.json` via `audioshake.auth.get_valid_token`). `auth set-key` stores
  the key without printing it; `auth login` runs the SDK browser flow; `auth whoami` reports the
  source without secrets; `auth logout` forgets the SDK session and clears the stored key.
  Secrets are never stored in SQLite.
- AudioShake is used through the official `audioshake` SDK, imported lazily inside the provider
  adapter (`lyrics/providers/audioshake.py`). Keep `audioshake` out of CLI startup imports.
- `tk vocal lyrics transcribe` defaults to AudioShake model `alignment` (`transcription`
  optional), caches by audio SHA-256 + provider/model/language, persists `remote_asset_id` /
  `remote_task_id` immediately, and resumes an active remote task instead of resubmitting. A
  submission whose outcome is unknown is stored as `submission_unknown` and never retried
  automatically (`--force` is the explicit opt-in). Never store API keys in SQLite. Local
  inference uses the same cache key with provider `local` and model `acestep-transcriber`.
- Managed artefacts live under `$XDG_DATA_HOME/toikhoi-kit/lyrics/<job_id>/` (or `--output`):
  `manifest.json`, `provider.raw.json`, `lyrics.json`, `lyrics.txt`, `lyrics.lrc`, `lyrics.srt`.
  Internal timestamps are integer milliseconds; missing provider timestamps stay `None`, never
  invented. Schema version is 1 (`lyrics` artifact, `lines`/`words`).
- `lyrics/analysis.py` derives phrases/gaps/repeated-block sections from stored timestamps; sections
  are marked `inferred: true`. Do not add fake confidence scores or lyric rewriting.
- SQLite defaults: `$TOIKHOI_KIT_LYRICS_DB` or `$XDG_DATA_HOME/toikhoi-kit/lyrics.sqlite3`;
  storage override `$TOIKHOI_KIT_LYRICS_DIR`. Tests inject a fake provider and temp DB.

### Vocal alignment (`vocal/alignment/`, `daw/ardour/alignment*.py`, `transaction.py`)

- P5-P10 DAW-aware workflow: `tk daw ardour grid inspect`, `tk daw ardour track alignment
  analyze|plan|apply|check|restore|fit-grid|run`, and standalone `tk vocal alignment
  anchors|match|plan|apply|check|fit-grid|doctor`. Bundled skill `vocal-beat-alignment`.
- Ardour tempo map is piecewise-constant only; tempo ramps and unsupported time domains raise
  explicit `ValueError`. Grid anchors at the tempo-map origin (not assumed second 0). Source
  offsets map via `source_to_timeline_time = position + source - source_start`.
- Analysis matches anchors to the fixed DAW grid with constrained monotonic DP (skip penalties,
  protected anchors) and classifies global offset / drift / local errors via RANSAC. Confidence is
  `0.5 * mean_anchor_confidence + 0.5 * inlier_ratio * exp(-residual_ms/100)`.
- Strategy: `NOOP`, `SHIFT_REGION`, `GLOBAL_STRETCH`, `LOCAL_WARP`, `COMPOSITE` (affine stretch +
  offset), `MANUAL_REVIEW`; `--mode` can force shift/stretch/local/none unless manual review.
  Presets: natural, bedroom-pop, indie-pop, rnb, pop, tight; `--strength`/thresholds configurable.
- Plans are deterministic validated JSON (`schema_version` 1.0, session XML fingerprint, safety
  block); stale fingerprints, locked regions and manual-review plans are refused. `run` previews
  unless `--apply` (then apply + QC + restore on failure).
- Transactions live under `<session_dir>/.toikhoi/alignment/{plans,backups,transactions,reports,`
  `cache}`; backups (`backup-NNN`) restore exact XML; original audio is never overwritten
  (corrected sources are new `*-aligned-*.wav` files). Pre-commit audio QC checks clipping, pitch
  and stretch ratio; `check` exits 4 on timing/audio/reference failures with configurable thresholds.
- Warping uses a librosa phase-vocoder fallback when Rubber Band CLI is unavailable (doctor warns);
  `RubberBandBackend` is present but its CLI flags still need verification against an installed
  binary.

### Microphone benchmark (`analysis/mic_benchmark.py`, `cli/commands/audio.py`)

- `tk audio mic-benchmark LABEL=PATH ... --out DIR [--timeline FILE]` compares simultaneous
  vocal-test recordings; first label is the timing reference and the others are envelope-aligned
  to it. Timeline JSON maps segment names to `[start, end]` seconds and overrides
  `DEFAULT_MIC_TIMELINE` (0–15 silence, 15–30 speaking, 30–45 sustained, 45–60 dynamic,
  60–75 sibilance/plosive, 75–120 real vocal); optional `transient` and `post_silence` spans
  feed transient and AGC heuristics.
- Metrics use the mono mixdown; clipping is checked on every original channel. Noise floor is
  the robust median in `silence` (tolerates the sync clap); SNR compares active vocal frames;
  frequency response is a relative vocal spectrum (not calibrated); THD stays unmeasured
  (`measured: false`) without a reference source; naturalness is intentionally unscored.
- `write_mic_benchmark_report` writes `metrics.json`, `comparison.html` and
  `plots/{waveform,spectrum,spectrogram,noise_snr}.png`; requires matplotlib (imported lazily).
  Tests: `tests/test_mic_benchmark.py`.

### Pipeline caching

Stages declare `depends_on` and `config_keys`. The cache key is a SHA-256 of the stage's
selected config, the pipeline seed and upstream stage keys; manifests live in
`<workdir>/.toikhoi/manifest.json`.

## Work Guidance

- Module folders use `__init__.py` re-exports for their public API; keep public surfaces small
  and typed. Ship `py.typed`; `hatchling` force-includes `presets/` and `schemas/` under
  `toikhoi_kit/` in the wheel, and runtime loaders check package data first with repo-root
  fallback for checkouts.
- Deterministic algorithms accept/use an explicit `seed`; default seeds are fixed.
- `cli`: follow the CLI contracts above for standardized domains; legacy aliases preserve old raw payloads/output codes until removed. Do not reintroduce domain logic into CLI modules. TK Pack CLI commands (`commands/pack.py`, `catalog.py`, `schema.py`, `sample_assets.py`) use the structured pack envelope and exit codes from `cli/_pack_support.py`; legacy sample registry commands keep raw `_fail` behavior.
- `packs`: canonical source is `pack.toml`/`pack.yaml` + `collections/*.yaml`; the SQLite catalog in `cache_dir()` is disposable and rebuilt atomically. Never hand-edit `catalog.sqlite`.
- Ardour live OSC: `daw/ardour/osc.py` is a `python-osc` UDP client (`ArdourOSCClient`,
  default 127.0.0.1:3819); `tk daw ardour osc play|stop|save|goto-start|gain|mute|solo|pan|action`.
  `tk daw ardour osc enable|disable|status` parses Ardour's XML config with stdlib `ElementTree`
  to locate `<Protocol name="Open Sound Control (OSC)" active="0|1" config=""/>` and replaces
  only that tag in place, preserving other settings, formatting and permissions atomically.
  Config is `~/.config/ardour9/config` or `$XDG_CONFIG_HOME/ardour9/config`; enable/disable
  refuse while `ardour9` is running unless `--force` (Ardour rewrites config on exit), and
  `--dry-run` previews. The client covers Ardour 9.11's OSC API: transport/editing, triggers
  (`trigger` / `list_simple_actions`), strip/master/monitor/select controls, plugins, sends,
  cue/foldback, surface/link config, and query replies via `request`/`receive`/`query_strip_state`
  on reply port 8000. Generic CLI: `tk daw ardour osc send ADDRESS [ARGS...]`,
  `osc trigger NAME [--value V]`, `osc query ADDRESS [ARGS...]`, `osc actions`. Strip ids are
  OSC strip identifiers (tracks first; master/monitor may be excluded from the strip list).
  Tests inject a fake client/socket; no real UDP in tests.
- Ardour offline XML/CLI commands (`tk daw ardour session|track|region|plugin|automation|grid|project`, inspect/copy/render/alignment/transaction APIs) stay supported alongside live OSC; agents may choose either. Do not remove or replace them when extending live control.
- Ardour plugin XML editing: `daw/ardour/plugin_specs.py` defines `SUPPORTED_PLUGINS`
  (`lsp-parametric-eq`, `lsp-compressor`, `lsp-deesser`, `airwindows-consolidated`,
  `lsp-limiter`) with LV2 URI, stereo channel count and control-port metadata (port index,
  symbol, display name, default, Toggle flag). `add_plugin(session, track, plugin, *,
  name=None, params=None, active=True, replace=False)` inserts an LV2 `Processor` after the
  route's existing processors and before its `meter`/`main-outs` processors, allocates ids
  above every numeric `id`/`audio-playlist`/`orig-track-id` (and `id-counter`), advances
  `id-counter`, writes the session XML atomically and returns `PluginInfo`. `params` accepts
  symbol, display name or port-number keys; bool/number/string values are normalized and a
  `dB` string suffix converts to linear amplitude (`10**(dB/20)`). Same-name plugins require
  `replace=True` (replaced in place); unknown plugins/params/tracks raise `ValueError` /
  `KeyError`. `remove_plugin` removes by display name or numeric id. CLI:
  `tk daw ardour plugin add <session> --track T --plugin KEY [--name N] [--param SYM=VAL]...
  [--active/--inactive] [--replace]` and `tk daw ardour plugin remove <session> PLUGIN --track T`.
  Tests: `tests/test_ardour_plugins.py`.
- Live OSC gotchas verified on Ardour 9.11: replies arrive on UDP 8000; `/access_action` takes
  action names from `ardour9 -A` (e.g. `Common/Save`); `/strip/state/#current_value` indexes
  routes from 0 while OSC strip ids start at 1 (client sends `strip_id - 1`); hiding a strip
  (`/strip/hide`) removes it from the strip list so later numeric ids shift (re-query first;
  strip_types bit 9 via `/set_surface` reveals hidden strips to unhide them); `/strip/gain`
  queries use `fast_coefficient_to_dB` (~0.02 dB approximation); `/strip/pan_stereo_width`
  setter was accepted but ignored by Ardour on a stereo audio track in live testing.
- Ardour project registry: JSON at `$XDG_CONFIG_HOME/toikhoi-kit/ardour-projects.json`
  (`~/.config/...` fallback), keyed by session XML name unless `--name` overrides; CLI session
  commands resolve existing paths first, then registered names; successful `tk daw ardour open`
  auto-registers, `tk daw ardour register` does it explicitly, `tk daw ardour project list`
  lists entries.
- Never hardcode song names, vocal paths, BPMs, keys, session names or absolute paths.
- Do not add heavy AI deps at import time; keep them under the optional `ai` extra.
- Pipeline stage boundaries intentionally catch broad exceptions to record them in the manifest;
  CLI commands report errors cleanly via `CLIError`/`run_command`.

## Verification

- `uv run pytest tests/test_<area>*.py`
- `uv run ruff check src tests`
- `uv run ruff format --check src tests`
- `uv run mypy src/toikhoi_kit`
- `uv run python benchmarks/benchmark_cli.py --check` (startup latency/RSS targets)
- `uv run python benchmarks/benchmark_dsp.py` (DSP throughput in x realtime)

## Child DOX Index

None.
