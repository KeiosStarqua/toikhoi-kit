# Public API reference

Run `tk --help` or `tk <domain> [resource] <action> --help` for the CLI. All audio functions
take/return `toikhoi_kit.core.AudioBuffer` (float32, shape `(channels, frames)`) and are
non-destructive. CLI JSON output is emitted when stdout is piped (agents/scripts) or
`--format json`/`--json` is passed, and a short human view when stdout is a terminal or
`--format text` is passed. JSON envelopes are
`{schema_version, command, status, data, warnings, artifacts}` (errors on stderr with
`error`). `tk skill show` and `--skills` always print raw Markdown.

```python
from toikhoi_kit.core import AudioBuffer, TempoMap, mix_buffers
from toikhoi_kit.dsp import (
    Chain, HighPass, LowPass, BandPass, Notch, Compressor, Limiter, Gate,
    Reverb, Delay, Chorus, Saturator, Gain,
    compress, limit, gate, lowpass, highpass, bandpass, notch, adsr, envelope_follow,
    reverb, delay, chorus, saturate, pan, mid_side, stereo_width,
    time_stretch, pitch_shift, detect_clipping, detect_silence, detect_transients,
)
from toikhoi_kit.analysis import (
    tempo, onset_times, energy_curve, spectral_centroid, spectral_flatness,
    estimate_key, analyze,
)
from toikhoi_kit.vocal import VocalAnalyzer
from toikhoi_kit.theory import HarmonyEngine, parse_chord
from toikhoi_kit.midi import Note, MidiClip, write_midi, read_midi
from toikhoi_kit.rhythm import DrumPattern, load_preset, list_presets
from toikhoi_kit.synthesis import adsr, sine, saw, square, noise, synth_note, drum_hit
from toikhoi_kit.samples import Sample, SampleRegistry
from toikhoi_kit.lyrics import (
    LyricsArtifact, LyricsNotFoundError, build_context, hash_audio, normalize_raw,
    show_lyrics, transcribe_audio, validate_artifact, words_for_audio, lines_for_audio,
)
from toikhoi_kit.samples.slip_sound import (
    SlipSoundClient, SlipSoundConnection, install_opencode_mcp,
)
from toikhoi_kit.packs import (
    Asset, AssetResolver, Catalog, CollectionFile, CompileResult, PackCompiler,
    PackConflictError, PackDiagnostic, PackManifest, PackNotFoundError, PackRegistry,
    PackValidationError, PackValidator, RegisteredPack, SearchHit, SearchQuery,
    SearchResult, StaleCatalogError, ValidationResult, load_pack,
)
from toikhoi_kit.arrangement import Song, Section, load_song, save_song, diff_arrangements
from toikhoi_kit.mixing import gain_stage, sidechain_duck, apply_automation, mix_tracks
from toikhoi_kit.mastering import lufs, normalize_loudness, limit_peak, master, analyze_master
from toikhoi_kit.providers import (
    MusicProvider, ProviderError, JobStore, MozartProvider, LocalProvider,
)
from toikhoi_kit.daw.ardour import (
    ArdourSession, add_plugin, copy_session, remove_plugin, render_session,
)
from toikhoi_kit.pipeline import Pipeline, Stage, run_pipeline
from toikhoi_kit.skills import list_skills, get_skill, install_command, run_install
```

## Agent skills

`tk --skills` prints the bundled Markdown skills (including `tk-packs` for the TK Pack System).
`tk skill list|show <name>` inspects them; `tk skill install` installs them into the current project via `bunx skills add`
(preferred) or `npx skills add`, copying to `.agents/skills/<name>/SKILL.md` and writing
`skills-lock.json`. `--skill`, `--agent`, `--force`, `--runtime`, `--cwd`, `--dry-run`, and
`--json` are supported. From Python, use `toikhoi_kit.skills.install_command()` or
`run_install()`. Deprecated `tk skills ...` aliases remain during migration.

## Slip Sound MCP

`tk slip-sound` wraps the local Slip Sound sample-library MCP server. The client finds the
running app's `mcp-connection.json` (Electron `~/.config/Slip Sound/` or Rune
`~/.config/slip-sound-rune/`, overridable with `--connection` / `SLIP_SOUND_MCP_CONNECTION`),
uses its per-launch bearer token, and adapts tool arguments to the Electron or Rune schema.

```sh
tk slip-sound status | recent | open <folder> | reindex | categories
tk slip-sound search "kick" --category "Drum Chops" --limit 10 --offset 0
tk slip-sound uncategorized --page 1 --page-size 25
tk slip-sound get <path>
tk slip-sound set-category <path> "Drum Chops" --subcategory Kick
tk slip-sound clear-category <path>
tk slip-sound toggle-favorite <path>
tk slip-sound reveal <path>
tk slip-sound export <path> -o out.wav --sample-rate 48000 --bit-depth 24 \
  --start-sec 0 --end-sec 2 --gain-db -3
tk slip-sound install --project-dir . [--config .opencode/opencode.json] [--dry-run]
```

`install` verifies the live connection, merges `mcp.servers.slip-sound` as a `remote` entry
in the project's `.opencode/opencode.json` (or existing `.opencode/opencode.jsonc`) and adds
that file to `.gitignore` in git repos so the bearer token stays untracked. Tokens rotate on
each Slip Sound launch; re-run `install` after a restart. The token is never printed and is
read from the connection file at runtime. `--min-duration-sec` is supported by Rune only.

```python
from toikhoi_kit.samples import SlipSoundClient, install_opencode_mcp

with SlipSoundClient.connect() as client:
    hits = client.search("kick", category="Drum Chops", limit=10)
    client.set_category(hits["results"][0]["path"], "Drum Chops", "Kick")
    client.export_sound(hits["results"][0]["path"], "out/kick.wav", sample_rate=48000)
```

## Vocal lyrics

`tk vocal lyrics transcribe <vocal>` (or the alias `tk vocal transcribe <vocal>`) sends the vocal
to AudioShake (model `alignment` by default, or `transcription`), caches the result by audio
SHA-256 + provider/model/language in SQLite, and writes `manifest.json`, `provider.raw.json`,
`lyrics.json`, `lyrics.txt`, `lyrics.lrc` and `lyrics.srt` under managed storage (`--output`
overrides the directory). Query commands never call the provider:

```sh
tk vocal transcribe vocal.wav --provider local --model acestep-transcriber \
  --device cuda --language vi --json
tk vocal lyrics transcribe vocal.wav --language en --json
tk vocal lyrics transcribe vocal.wav --no-wait --json   # persist task; rerun to resume
tk vocal lyrics show vocal.wav [--from 30s --to 60s] [--bars 8:16 --bpm 134]
tk vocal lyrics words vocal.wav [--from 10s --to 20s]
tk vocal lyrics lines vocal.wav [--bars 8:16 --bpm 134]
tk vocal lyrics context vocal.wav --bpm 134 --profile arrangement \
  --include lines,phrases,gaps,sections,statistics --json
```

The `local` provider runs ACE-Step Transcriber (`ACE-Music/acestep-transcriber`, 11B Qwen2.5-Omni
architecture) in-process; it needs optional `torch` and `transformers>=4.53` installed and returns
untimed lyric/section lines (the model output contains no timestamps). Local flags:
`--device auto|cpu|cuda|cuda:0`, `--compute-type auto|bfloat16|float16|float32`. Inference is
synchronous (it finishes before `transcribe` returns, including with `--no-wait`).

`context` profiles: `text` (lyrics), `arrangement` (lines, phrases, gaps, sections, statistics),
`alignment` (lines, words), `full` (everything). `--from/--to` accept `ms`, `s`, `m`, `h`; `--bars`
is a 1-based inclusive bar range and requires `--bpm` (plus optional `--time-signature`, default
`4/4`). The SQLite DB defaults to `$XDG_DATA_HOME/toikhoi-kit/lyrics.sqlite3` and can be overridden
with `--db` / `TOIKHOI_KIT_LYRICS_DB`.

AudioShake authentication:

```sh
tk vocal lyrics auth login [--no-browser]       # browser sign-in, cached by the SDK
tk vocal lyrics auth set-key <key>              # or pipe key on stdin / hidden prompt
tk vocal lyrics auth whoami                     # show credential source, never the secret
tk vocal lyrics auth logout [--all]             # forget session + remove stored key
```

Priority: `AUDIOSHAKE_API_KEY` env > stored key in `$XDG_CONFIG_HOME/toikhoi-kit/credentials.json`
(owner-only permissions; override path with `TOIKHOI_KIT_CREDENTIALS`) > SDK cached login session.
Secrets are never stored in the SQLite cache.

## Packs, catalog and schemas

The `tk` CLI exposes four TK Pack System v1 groups:

- `tk pack` — `init`, `validate`, `add`, `remove`, `list`, `info`, `path`, `enable`/`disable`,
  `build`, `sync`, `status`, `doctor`, `scan`, `index`, `migrate`.
- `tk catalog` — `info`, `stats`, `path`, `verify`, `rebuild`, `clean`, `doctor`.
- `tk schema` — `list`, `show`, `export`, `validate` for `schemas/*.schema.json` (`pack`,
  `collection`, `sample`; alias `asset`).
- `tk sample` — `search`, `list`, `info`, `source`, `path`, `fetch`, `export`, `verify`, `play`,
  `analyze`, `qc`, `recommend` operate on the compiled catalog by UID; legacy `ingest`,
  `analyze`, `chop`, `validate`, and `search --registry` still use `SampleRegistry`.

`pack.toml`/`pack.yaml` and `collections/*.yaml` are canonical; `catalog.sqlite` is disposable
and rebuilt atomically. Search results carry `uid` (`pack-id:asset-id`), source navigation
(`source_file`, `source_pointer`, `source_line`), availability, and `match_reasons`. Packs are
untrusted data and never executed.

```python
from toikhoi_kit.packs import (
    AssetResolver, Catalog, PackCompiler, PackManifest, PackRegistry,
    PackValidator, SearchQuery, load_pack,
)

loaded = load_pack("./my-pack")
manifest: PackManifest = loaded.manifest
registry = PackRegistry()
registry.add("./my-pack")
result = PackCompiler().compile(registry)
catalog = Catalog(registry=registry)
page = catalog.search(SearchQuery(text="kick", kind="one-shot", limit=5))
path = AssetResolver(catalog).path("acme/demo:kick-01")
```

## Examples

```python
# Processing chain
buf = AudioBuffer.load("vocal.wav")
processed = Chain([HighPass(90), Compressor(threshold_db=-20, ratio=3), Reverb(wet=0.1)]).process(buf)

# Vocal report
report = VocalAnalyzer.analyze("vocal.wav", bpm=134, key="Db major")
print(report.phrases, report.high_intensity_regions)
data = report.to_dict()

# Vocal beat alignment diagnosis (onsets, grid phase, drift)
from toikhoi_kit.vocal import analyze_alignment

alignment = analyze_alignment("vocal.wav", bpm=108, subdivision=16)
print(alignment.diagnosis, alignment.phase.offset_seconds)

# DAW-aware plan/apply + QC (or via `tk daw ardour track alignment ...`)
from toikhoi_kit.vocal.alignment import (
    AlignmentConfig,
    analyze_wav_alignment,
    create_alignment_plan,
)
analysis = analyze_wav_alignment("vocal.wav", bpm=108, config=AlignmentConfig())
plan = create_alignment_plan(analysis)

# Harmony
engine = HarmonyEngine(key="Db major", bpm=134)
prog = ["Dbmaj7", "Ab", "Bbm7", "Gbmaj7"]
rep = engine.validate_progression(prog)
bass = engine.generate_bassline(prog, bars_per_chord=1)
voicing = engine.generate_voicings("Bbm7", inversion=1)

# Drums
pattern = load_preset("bedroom_pop", bpm=134, bars=2)
pattern = pattern.humanize(timing_ms=8, velocity_percent=12, seed=42)
pattern.export_midi("drums.mid")
audio = pattern.render()

# Arrangement
song = Song(name="my-song", bpm=134, key="Db major")
song.add_section("intro", bars=8).add("keys", "pad")
song.add_section("chorus_2", bars=16).add("drums", "sub_bass", "keys", "vocal").automate(
    track="keys", parameter="gain_db", value=-3.0, bar=8.0
)
ir = song.to_ir()
save_song(song, "arrangement.yaml")

# Samples
sample = Sample.ingest("drums.wav", instrument="drums", style="bedroom-pop", tags=["warm"])
analysis = sample.analyze()
clips = sample.chop(mode="bars", bars=1, target_bpm=134)
for clip in clips:
    clip.apply_edge_fades(3.0).buffer.save(f"chops/{clip.metadata.id}.wav")
registry = SampleRegistry("library/samples/registry.json")
registry.register(sample)

# Mastering QC
print(analyze_master(audio))

# Providers
provider = MozartProvider.from_env()          # reads MOZART_API_KEY / base URL
job = provider.generate(MusicRequest(prompt="bedroom pop keys loop", instrument="keys", bpm=134, key="Db major", bars=8))
paths = provider.wait_and_download(job, "generated/", fmt="wav")

# Ardour
session = ArdourSession("v6")
print(session.inspect())
copy_session("v6", "v7")                       # new XML + new UUID; audio/peaks symlinked
copy_session("v6", "v7", name="my-song-v7")    # optional project name, folder stays v7
render_session("v7", "renders/v7.wav", bits=24)

# Pipeline
results = run_pipeline("pipeline.yaml", workdir="out")
```

See module docstrings for argument details. `AGENTS.md` documents development rules.
