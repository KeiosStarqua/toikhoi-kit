---
name: toikhoi-kit
description: "Use toikhoi-kit (tk CLI or toikhoi_kit Python SDK) for programmable music production: audio inspection and DSP, vocal and harmony analysis, drum patterns, sample chopping and registry, arrangement IR, mixing and mastering QC, Mozart AI generation, cached pipelines, and Ardour session inspection/rendering. Load before running tk or importing toikhoi_kit in a music project."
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
- Run `tk <group> --help` for exact arguments. Piped stdout is JSON automatically (agents);
  a terminal gets the human view, and `--json` forces JSON anywhere.

## Install skills into a project

`tk skills install` delegates to the `skills` CLI, preferring `bunx skills` and falling
back to `npx skills`:

```sh
tk skills install                      # all bundled skills into .agents/skills (copy)
tk skills install --skill 'tk-*'       # subset by name/glob
tk skills install --agent opencode     # target a specific agent
tk skills install --runtime npx        # force npx instead of bunx
tk skills install --force              # reinstall existing skills
tk skills install --dry-run            # print the underlying command
tk skills list                         # bundled skill names + descriptions
tk skills show tk-vocal-harmony        # print one skill
tk --skills                            # print every bundled skill as Markdown
```

## Skills in this kit

| Skill | Use for |
| --- | --- |
| `tk-vocal-harmony` | Vocal analysis, pitch/phrases/intensity, chord validation, basslines, voicings, MIDI |
| `tk-rhythm-samples` | Drum patterns/presets, deterministic synthesis, sample ingest/chop/registry |
| `tk-arrangement-mix-master` | Song YAML/IR, mixing, mastering QC, cached pipeline |
| `tk-daw-providers` | Mozart AI / local provider, Ardour inspect and render |

## Core commands

```sh
tk audio inspect file.wav --json
tk vocal analyze vocal.wav --bpm 120 --key "C major" --json
tk harmony validate song.yaml
tk rhythm list
tk rhythm render --style bedroom_pop --out drums.wav --bpm 120
tk sample ingest drums.wav --registry library/samples/registry.json
tk sample chop drums.wav --mode bars --bars 1 --bpm 120 --out-dir chops
tk dsp compress vocal.wav --out vocal_comp.wav
tk arrange validate arrangement.yaml
tk qc audio mix.wav --json
tk pipeline run pipeline.yaml --workdir out
```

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
