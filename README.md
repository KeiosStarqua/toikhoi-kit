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
tk doctor
tk audio inspect vocal.wav --format json
tk audio check vocal.wav
tk audio analyze vocal.wav
tk audio trim vocal.wav --start-sec 0.5 --end-sec 2.0 -o trimmed.wav
tk vocal analyze vocal.wav --bpm 134 --key "Db major"
tk vocal detect phrase vocal.wav
tk vocal detect pitch vocal.wav
tk vocal detect intensity vocal.wav
tk vocal alignment analyze vocal.wav --bpm 108
tk vocal alignment offset vocal.wav --bpm 108
tk vocal alignment drift vocal.wav --bpm 108
tk vocal alignment plan vocal.wav --bpm 108 --preset indie-pop -o alignment.json
tk vocal alignment apply vocal.wav --plan alignment.json -o vocal-aligned.wav
tk vocal alignment check vocal-aligned.wav --bpm 108
tk vocal alignment fit-grid vocal.wav --json
tk daw ardour grid inspect v1 --json
tk daw ardour track alignment analyze v1 Vocal --json
tk daw ardour track alignment plan v1 Vocal --preset indie-pop -o alignment.json
tk daw ardour track alignment apply v1 Vocal --plan alignment.json --dry-run
tk daw ardour track alignment apply v1 Vocal --plan alignment.json --backup
tk daw ardour track alignment check v1 Vocal --json
tk daw ardour track alignment restore v1 Vocal --json
tk harmony validate chords.yaml
tk harmony suggest --key "C major" --bars 4
tk harmony chord inspect Dbmaj7
tk harmony bassline generate --progression "Db, Ab, Bbm, Gb" --key "Db major" --bpm 134 -o bass.mid
tk rhythm preset list
tk rhythm preset inspect bedroom_pop
tk rhythm render bedroom_pop --out drums.wav --bpm 134
tk rhythm export-midi bedroom_pop --out drums.mid --bpm 134
tk midi inspect drums.mid
tk sample add loop.wav --registry library/samples/registry.json --style bedroom_pop
tk sample analyze loop.wav
tk sample chop loop.wav --mode bars --bars 1 --bpm 134 --output-dir samples/chops
tk sample search --registry library/samples/registry.json --instrument drums
tk sample check --all --registry library/samples/registry.json
tk sample generate --provider local --prompt "test tone" --output-dir generated
tk synth tone --waveform sine --frequency-hz 55 --duration-sec 2 -o sub-bass.wav
tk dsp compress vocal.wav -o vocal_comp.wav
tk dsp filter vocal.wav -o vocal_filt.wav --highpass-hz 80 --lowpass-hz 6000
tk dsp chain apply vocal.wav --config vocal-chain.yaml -o vocal_processed.wav
tk audio spectrogram vocal.wav -o vocal_spec.png
tk audio mic-benchmark laptop=laptop.wav iphone=iphone.wav --out mic-report
tk arrangement inspect arrangement.yaml
tk arrangement validate arrangement.yaml
tk arrangement diff old.yaml new.yaml
tk arrangement build arrangement.yaml -o arrangement.ir.json

# TK Pack System v1 (manifest-first packs, disposable SQLite catalog)
tk pack init my-pack
tk pack validate ./my-pack
tk pack add ./my-pack
tk pack build --all
tk pack list
tk pack info example/sample-pack
tk pack status
tk pack doctor
tk pack scan ./my-pack
tk pack index ./my-pack            # dry-run plan; add --write to update source YAML
tk pack migrate --from library/samples/registry.json --output my-pack --format yaml --dry-run
tk catalog info
tk catalog stats
tk catalog path
tk catalog verify
tk catalog rebuild
tk catalog clean
tk catalog doctor
tk sample search "soft kick" --kind one-shot --bpm 90 --bpm-tolerance 4 --limit 5 --json
tk sample list --pack-id example/sample-pack --limit 10
tk sample info example/sample-pack:soft-bedroom-kick-01
tk sample source example/sample-pack:soft-bedroom-kick-01
tk sample path example/sample-pack:soft-bedroom-kick-01
tk sample fetch example/sample-pack:soft-bedroom-kick-01 --out ./fetched
tk sample export example/sample-pack:soft-bedroom-kick-01 --output ./export/kick.json
tk sample verify example/sample-pack:soft-bedroom-kick-01
tk sample recommend --bpm 90 --key "C major" --limit 5
tk schema list
tk schema show sample
tk schema export pack --format json --out pack.schema.json
tk schema validate ./my-pack/pack.toml
tk mix gain-stage kick.wav bass.wav
tk mix render kick.wav bass.wav -o mix.wav
tk mix sidechain bass.wav --trigger kick.wav -o bass_ducked.wav --depth-db -6
tk master analyze mix.wav
tk master check mix.wav
tk master render mix.wav --target-lufs -14 --ceiling-db -1 -o master.wav
tk pipeline validate pipeline.yaml
tk pipeline plan pipeline.yaml
tk pipeline run pipeline.yaml --workdir out
tk sample generate --provider mozart --prompt "warm Rhodes loop" --bpm 134 --key "Db major" --dry-run
tk daw ardour open v6 --dry-run
tk daw ardour register v1 --name kham-pha-v1   # register for opening by name anywhere
tk daw ardour open kham-pha-v1                 # auto-registers on successful open too
tk daw ardour project list
tk daw ardour session inspect v6
tk daw ardour session check v6
tk daw ardour session copy v6 v7 --name my-song-v7  # optional session name
tk daw ardour session render v6 --out renders/v6.wav --bits 24 --dry-run
tk daw ardour track list v6
tk slip-sound status
tk slip-sound search kick --category "Drum Chops" --limit 5
tk slip-sound set-category audio/chops/kick.wav "Drum Chops" --subcategory Kick
tk slip-sound export audio/chops/kick.wav -o out/kick.wav --sample-rate 48000
tk slip-sound install --project-dir .   # merges MCP entry into .opencode/opencode.json

# Studio Noir release site + here.now hosting (Vue 3 + Tailwind single-file template)
tk web build site.yaml -o dist          # persistent player, versions, A/B compare, lyrics
tk web release add site.yaml kham-pha --title "Khám Phá" --artist ToiKhoi --year 2026
tk web version add site.yaml kham-pha v7 --title "v7 Final mix" --audio "Final=exports/v7.wav" --featured
tk web add-audio site.yaml --release-id kham-pha --section-id v7 --audio "Stems=v7-stems.wav"
tk web add-audio site.yaml --release-id kham-pha --section-id v8 --audio "beat:Beat=v8-beat.wav" --audio "final:Final=v8-final.wav"  # listeners switch renders per version (final default)
tk web site set site.yaml --brand "Minh Anh" --brand-mark MA --eyebrow "Indie Pop" --accent "#C26D5B" --css theme.css
tk web publish dist --slug my-song --dry-run
tk web publish site.yaml --title "My Song"   # build + publish in one step
tk web list --scope-all                # list your here.now Sites (account + shared/workspaces)

# Agent skills
tk --skills
tk skill list
tk skill show tk-vocal-harmony
tk skill install                     # delegates to bunx skills, falls back to npx skills
tk skill install --dry-run --skill 'tk-*'
```

All commands support `--help`. Output follows herdr-core: a terminal (TTY) gets the short human
view, piped stdout (scripts/agents) gets the JSON envelope automatically, and `--format json`
(or `--json`) forces JSON anywhere; `--format text` forces human text. The envelope is
`{schema_version, command, status, data, warnings, artifacts}`. Exit codes: `0` ok, `1`
execution error, `2` bad arguments, `3` resource not found, `4` validation/quality check failed,
`5` provider failed, `6` external dependency missing. Old command names (`arrange`, `qc`,
`skills`, `generate sample`, `daw ardour inspect|copy|render`, `rhythm list|generate`,
`sample ingest|validate`, `vocal phrases|pitch|intensity`, `dsp spectrogram`) remain as
deprecated aliases during migration. Commands never overwrite their source audio in place.

TK Pack System v1 is manifest-first: `pack.toml` (or `pack.yaml`/`pack.yml`) and
`collections/*.yaml` are the canonical source of truth; the SQLite catalog at
`$TOIKHOI_KIT_CACHE_DIR/catalog.sqlite` (default `~/.cache/toikhoi-kit/catalog.sqlite`) is a
disposable compiled cache with FTS5. Never edit the catalog directly — edit source and run
`tk pack validate` / `tk pack build` (or `tk catalog rebuild`). Packs are registered in
`$TOIKHOI_KIT_CONFIG_DIR/packs.toml`. Search JSON uses the schema-versioned envelope with
`uid`, `match_reasons`, availability, and source navigation; errors use a JSON envelope on
stderr with documented exit codes. Legacy `--registry library/samples/registry.json` sample
commands and `SampleRegistry` remain supported.

## Modules

| Module | Responsibility |
| --- | --- |
| `core` | `AudioBuffer` (float32, channels×frames), `TempoMap`, timebase, Pydantic models |
| `audio` | Buffer load/save/mix helpers |
| `dsp` | Filters, dynamics, envelopes, spatial, effects, time/pitch, detection, `Chain` |
| `analysis` | Tempo/beats, onsets, energy/spectral curves, key estimate, summary report |
| `vocal` | `VocalAnalyzer` → pitch contour, phrases, breath, silence, intensity regions; `vocal.alignment` → onsets/anchors, matching, downbeat/fit-grid, plans, pitch-preserving warp, QC |
| `daw/ardour` | Session inspect/render/copy, real tempo/meter grid reader, transaction-safe vocal alignment analyze/plan/apply/check/restore |
| `theory` | `HarmonyEngine`: chord parse/validate/suggest, melody analysis, bassline, voicings |
| `midi` | Beat-based `Note`, `MidiClip`, SMF read/write (960 PPQ default) |
| `rhythm` | `DrumPattern`, deterministic humanize, MIDI export, render, YAML preset library |
| `synthesis` | ADSR, oscillators, drum one-shots, deterministic pattern rendering |
| `samples` | Ingest, analyze, chop (bars/equal/transients), validate, JSON `SampleRegistry`, Slip Sound MCP client + OpenCode MCP install |
| `packs` | TK Pack v1: `PackManifest`, `PackValidator`, `load_pack`, `PackRegistry`, `PackCompiler`, `Catalog`, `SearchQuery`/`SearchResult`, `AssetResolver` |
| `schema` | JSON schemas under `schemas/` (`pack`, `collection`, `sample`/`asset`) served by `tk schema` |
| `arrangement` | `Song`/`Section` → DAW-agnostic `ArrangementIR`, YAML, validation, diff |
| `mixing` | Gain staging, sidechain ducking, gain automation, track mixdown |
| `mastering` | LUFS, true peak, peak limiting, loudness normalization, QC report |
| `providers` | `MusicProvider` protocol, `JobStore`, `MozartProvider`, `LocalProvider` |
| `daw.ardour` | Session XML inspection, GUI open (`ardour9`) and project-name registry, session copy (shared audio/peaks symlinks), plugin scan path config, plugin chain XML add/remove, headless render |
| `web` | `SiteManifest`/`build_site` Studio Noir static release sites (persistent player, versions, A/B compare, lyrics, notes) via bundled Vue/Tailwind single-file template; `publish_site` here.now hosting client |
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

CI runs lint/format, typecheck, the full pytest suite and `uv build` in GitHub Actions
(`.github/workflows/ci.yml`) on every push/PR; don't run the full/heavy suite on the laptop.
Releases are cut by pushing a `vX.Y.Z` tag: `.github/workflows/release.yml` verifies, builds,
publishes to PyPI via trusted publishing (environment `pypi`) and creates a GitHub Release.

## Known limitations

- Ardour integration covers session inspection, GUI open (`ardour9`), session copy,
  plugin chain XML add/remove for supported LV2 plugins and `ardour9-export` rendering;
  source audio is never edited, session copy only rewrites the new session's name, UUID and
  audio-search path, and track/region/layout editing beyond plugins is not implemented.
- Mozart provider targets the documented REST flow used by the companion project; no official
  status endpoint, so `get_status` uses the local job store or a one-shot wait probe.
- Vocal high-intensity/breath regions, sample instrument classification and key estimates are
  heuristics — confirm with listening.
- `lufs` falls back to RMS dB for clips shorter than 0.4 s or silent audio; mastering is one
  normalize-then-limit pass.
- `tk slip-sound` talks to the loopback MCP server of a running Slip Sound app (Settings →
  MCP server on) and reads the per-launch bearer token from the app's `mcp-connection.json`
  (`~/.config/Slip Sound/` or Rune's `~/.config/slip-sound-rune/`); re-run
  `tk slip-sound install` after restarting Slip Sound because the token rotates. Export
  effects map to the Electron app's processing schema.
