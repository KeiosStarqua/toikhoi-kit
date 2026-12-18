---
name: tk-rhythm-samples
description: "Build drum patterns, render deterministic drums, and manage sample libraries with toikhoi-kit (tk CLI / toikhoi_kit SDK): DrumPattern presets, humanize, MIDI export, offline synthesis, sample ingest/analyze/chop, fades/DC removal, validation and the JSON sample registry. Use for grooves, beats, drum kits, chops, or sample search."
---

# Rhythm and samples with toikhoi-kit

## Drum patterns

```sh
tk rhythm preset list
tk rhythm preset inspect bedroom_pop
tk rhythm render bedroom_pop --out drums.wav --bpm 134 --bars 2 --seed 42
tk rhythm export-midi bedroom_pop --out drums.mid --bpm 134 --bars 2 --seed 42
tk rhythm audition half_time --bpm 134 --bars 2 --out out/audition.wav
```

Legacy `tk rhythm list` / `tk rhythm generate` aliases remain during migration.

Preset names use underscores: `ambient_pop`, `bedroom_pop`, `half_time`, `lofi`,
`minimal_rnb`, `pop_ballad`. No hardcoded song values live in presets; pass `--bpm`/`--bars`.

SDK:

```python
from toikhoi_kit.rhythm import DrumPattern, load_preset, list_presets

pattern = load_preset("bedroom_pop", bpm=134, bars=2)
# Or build one:
pattern = DrumPattern(bpm=134, bars=2, steps_per_bar=16)
pattern = pattern.kick([0, 10, 16, 26]).snare([8, 24]).hihat(range(0, 32, 2))

# humanize returns a NEW pattern; assign it.
pattern = pattern.humanize(timing_ms=8, velocity_percent=12, seed=42)

notes = pattern.events()  # toikhoi_kit.midi.Note list, beats domain
pattern.export_midi("drums.mid")  # channel 10, 960 PPQ by default
audio = pattern.render()  # 48 kHz stereo AudioBuffer, deterministic synthesis
audio.save("drums.wav")
```

Gotchas:

- `humanize` is non-mutating; forgetting `pattern = pattern.humanize(...)` silently drops it.
- Step indices span the whole pattern (`bars * steps_per_bar`); out-of-range steps raise.
- `render(kit=...)` accepts a mapping of drum names/pitches to sample file paths or
  `AudioBuffer`s; default has no external samples and synthesizes kick/snare/hat/etc.
- `humanize` produces the same events for the same seed and note order.
- Default synth names/pitches are in `toikhoi_kit.synthesis.DRUM_NOTES` and `drum_hit`.

## Sample ingest and analysis

```sh
tk sample add loop.wav --registry library/samples/registry.json --style bedroom_pop --tag warm
tk sample list --registry library/samples/registry.json
tk sample inspect <id> --registry library/samples/registry.json
tk sample analyze loop.wav --json
tk sample search --registry library/samples/registry.json --instrument drums --style bedroom_pop
tk sample check loop.wav
tk sample check --all --registry library/samples/registry.json
tk sample generate --provider local --prompt "warm keys" --bpm 134 --key "Db major" --bars 2 -o samples/keys.wav
```

Legacy `tk sample ingest` / `tk sample validate` aliases remain during migration.

SDK:

```python
from toikhoi_kit.samples import Sample, SampleRegistry

sample = Sample.ingest("loop.wav", instrument="drums", style="bedroom_pop", tags=["warm"])
info = sample.analyze()
# keys: duration, sample_rate, channels, peak_db, rms_db, bpm, key, transients, estimated_instrument

registry = SampleRegistry("library/samples/registry.json")
registry.register(sample, overwrite=True)
registry.save()
matches = registry.search(instrument="drums", style="bedroom_pop", tags=["warm"], text=None)
```

Analysis limitations: instrument class is a lightweight heuristic (`drums`/`bass`/`vocal`/
`other`), key/BPM come from librosa and can be wrong on sparse loops — validate by ear.
`SampleRegistry.register` auto-saves when the registry was created with a path.

## Chopping

```sh
# Fixed bar grid at a target tempo (default 134 BPM); drops trailing partial windows.
tk sample chop loop.wav --mode bars --bars 1 --bpm 134 --output-dir chops --registry library/samples/registry.json
# Equal slices / transient slices:
tk sample chop loop.wav --mode equal --count 8 --output-dir chops
tk sample chop loop.wav --mode transients --output-dir chops
```

SDK:

```python
clips = sample.chop(mode="bars", bars=1, target_bpm=134)
clips = sample.chop(mode="equal", count=4)
clips = sample.chop(mode="transients", min_length_s=0.05)

for i, clip in enumerate(clips, 1):
    clip = clip.remove_dc_offset().apply_edge_fades(ms=3.0)
    issues = clip.validate()  # clipping, silence, too short, non-finite, metadata mismatch
    clip.buffer.save(f"chops/loop_{i:02d}.wav")
```

Clip metadata inherits source style/tags/instrument, with `bpm=target_bpm` and `bars=bars`
for bar chops. `validate()` flags peak above -0.1 dBFS, RMS below -60 dBFS, duration under
50 ms, non-finite samples, and sample-rate mismatches.

## Slip Sound sample library (MCP)

```sh
tk slip-sound status                         # running library + connection source
tk slip-sound search kick --category "Drum Chops" --limit 10
tk slip-sound set-category <path> "Drum Chops" --subcategory Kick
tk slip-sound install --project-dir .        # write .opencode/opencode.json (gitignored)
```

The connection token is read from the running Slip Sound app's `mcp-connection.json`
(`~/.config/Slip Sound/` or `~/.config/slip-sound-rune/`; override with `--connection` or
`SLIP_SOUND_MCP_CONNECTION`). Tokens rotate on each app launch: re-run `tk slip-sound install`
after restarting Slip Sound and never commit the generated `.opencode/opencode.json`.

## Rules

- Originals stay untouched; write chops to a project `samples/` or `chops/` folder.
- Use `--registry` in the music project (e.g. `library/samples/registry.json`) so metadata
  is searchable later; IDs are filename-derived slugs with a short path hash.
- Record real analysis results (BPM/key/transient counts) and flag uncertain boundaries for
  human audition; never claim a chop is clean without checking edges/fades.
