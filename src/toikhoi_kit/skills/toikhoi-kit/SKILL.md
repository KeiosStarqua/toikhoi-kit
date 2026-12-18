---
name: toikhoi-kit
description: "Use toikhoi-kit (tk CLI or toikhoi_kit Python SDK) for programmable music production: audio inspection/editing and DSP, vocal and harmony analysis, drum patterns, sample library and generation, arrangement IR, mixing and mastering QC, Mozart AI generation, cached pipelines, and Ardour session inspection/rendering. Load before running tk or importing toikhoi_kit in a music project."
---

# toikhoi-kit

`toikhoi-kit` is a song-agnostic SDK (`toikhoi_kit`) and CLI (`tk`) for offline music
production. Song decisions (lyrics, vocals, BPM, key, chord progressions, session names)
belong in the music project; reusable audio/DSP/music-theory logic lives in the SDK.

## Ground rules

- Never overwrite source audio or approved bounces. Write to a new path (`--out`, `--out-dir`)
  or a new versioned file; the CLI refuses in-place overwrite for basic transforms.
- Every SDK audio function returns a new `AudioBuffer` (float32, shape `(channels, frames)`).
- `tk` does not modify Ardour sessions; Ardour support is read-only inspection plus
  `ardour9-export` rendering.
- Results from vocal intensity/breath detection, sample classification, key/tempo estimates
  and `detect_dissonance` are heuristics. Confirm musical decisions by listening and report
  measured audio stats (`lufs`, `peak_db`, `true_peak_db`) instead of claiming it sounds good.
- Mozart generation spends credits. Always run with `--dry-run` first and keep job ids; jobs
  persist in the provider's `JobStore`.
- Long renders/batches belong in the project's job scheduler (e.g. pueue), not the SDK.
- Run `tk <domain> [resource] <action> --help` for exact arguments. Piped stdout is a JSON
  envelope automatically (agents); a terminal gets the human view. `--format json|text` or
  `--json` override it anywhere. JSON envelope keys: `schema_version`, `command`, `status`
  (`ok`/`failed`), `data`, `warnings`, `artifacts`; errors go to stderr as JSON with an
  `error` object. `tk skill show` and `--skills` always print raw Markdown.
- Exit codes: `0` ok, `1` execution error, `2` bad arguments, `3` resource not found,
  `4` validation/quality check failed, `5` provider failed, `6` external dependency missing.
- Deprecated aliases from the old CLI (`tk arrange`, `tk qc`, `tk skills`, `tk generate
  sample`, `tk daw ardour inspect|copy|render`, `tk rhythm list|generate`, `tk sample
  ingest|validate`, `tk vocal phrases|pitch|intensity`, `tk dsp spectrogram`) still work
  during migration but new work should use the domain commands below.

## Install skills into a project

`tk skill install` delegates to the `skills` CLI, preferring `bunx skills` and falling
back to `npx skills`:

```sh
tk skill install                      # all bundled skills into .agents/skills (copy)
tk skill install --skill 'tk-*'       # subset by name/glob
tk skill install --agent opencode     # target a specific agent
tk skill install --runtime npx        # force npx instead of bunx
tk skill install --force              # reinstall existing skills
tk skill install --dry-run            # print the underlying command
tk skill list                         # bundled skill names + descriptions
tk skill show tk-vocal-harmony        # print one skill
tk --skills                           # print every bundled skill as Markdown
```

## Skills in this kit

| Skill | Use for |
| --- | --- |
| `tk-vocal-harmony` | Vocal analysis, pitch/phrases/intensity, chord validation, basslines, voicings, MIDI |
| `tk-rhythm-samples` | Drum patterns/presets, deterministic synthesis, sample ingest/chop/registry |
| `tk-arrangement-mix-master` | Song YAML/IR, mixing, mastering QC, cached pipeline |
| `tk-daw-providers` | Mozart AI / local provider, Ardour session inspect/track/region/plugin/automation/render |
| `tk-packs` | Sample packs: manifest/SQLite catalog, search, source mapping and asset resolution |

## Core commands

```sh
tk audio inspect file.wav --json
tk audio check file.wav
tk audio trim file.wav --start-sec 0.5 --end-sec 2.0 -o trimmed.wav
tk vocal analyze vocal.wav --bpm 120 --key "C major" --json
tk harmony validate song.yaml
tk rhythm preset list
tk rhythm render bedroom_pop --out drums.wav --bpm 120
tk sample add drums.wav --registry library/samples/registry.json
tk sample chop drums.wav --mode bars --bars 1 --bpm 120 --output-dir chops
tk dsp compress vocal.wav -o vocal_comp.wav
tk arrangement validate arrangement.yaml
tk master analyze mix.wav --json
tk master check mix.wav
tk pipeline run pipeline.yaml --workdir out
tk daw ardour session inspect v6 --json
```

`tk slip-sound` talks to the local Slip Sound sample-library MCP server (`status`, `search`,
`get`, `categories`, `uncategorized`, `open`, `recent`, `reindex`, `set-category`,
`clear-category`, `toggle-favorite`, `export`, `reveal`) and `tk slip-sound install` merges
the remote MCP entry into a project's `.opencode/opencode.json` (gitignored) using the live
bearer token from the running app; re-run after Slip Sound restarts.

Also available: `tk audio analyze|check|convert|resample|split|concat|fade|spectrogram`,
`tk synth tone|note|noise|drum-hit`, `tk midi inspect|validate|create`,
`tk daw ardour track|region|plugin|automation list`, `tk pipeline validate|plan`,
`tk master normalize|limit|render`, `tk version` and `tk doctor`.

## Python SDK quick start

```python
from toikhoi_kit.audio import AudioBuffer
from toikhoi_kit.dsp import Chain, HighPass, Compressor, Reverb
from toikhoi_kit.vocal import VocalAnalyzer
from toikhoi_kit.theory import HarmonyEngine
from toikhoi_kit.rhythm import load_preset
from toikhoi_kit.arrangement import Song, save_song
from toikhoi_kit.mastering import analyze_master

buf = AudioBuffer.load("vocal.wav")
processed = Chain([HighPass(90), Compressor(threshold_db=-20, ratio=3), Reverb(wet=0.1)]).process(
    buf
)
report = VocalAnalyzer.analyze("vocal.wav", bpm=120, key="C major")
print(report.to_dict())
print(analyze_master(processed))
```

Keep generated arrangement/session artifacts inside the music project directory. See
`README.md`, `docs/api/README.md` and `docs/algorithms/README.md` for full APIs and caveats.
