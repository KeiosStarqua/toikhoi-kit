---
name: tk-arrangement-mix-master
description: "Arrange, mix, master and QC music with toikhoi-kit (tk CLI / toikhoi_kit SDK): Song/Section arrangement IR and YAML validation/diff, gain staging, sidechain ducking, gain automation, track mixing, LUFS normalization, true-peak checks, limiting, and cached production pipeline stages. Use for arrangement files, mix automation, mastering QC, or pipeline runs."
---

# Arrangement, mixing, mastering and pipeline

## Arrangement IR (DAW-agnostic)

```yaml
# arrangement.yaml — sections are ordered; bars are positive integers
name: my-song
bpm: 134
key: "Db major"
beats_per_bar: 4
sections:
  - name: intro
    bars: 8
    tracks: [keys, pad]
  - name: chorus_2
    bars: 16
    tracks: [drums, sub_bass, keys, pad, vocal]
    automation:
      - track: keys
        parameter: gain_db
        value: -3
        bar: 8
```

```sh
tk arrangement validate arrangement.yaml
tk arrangement inspect arrangement.yaml --json
tk arrangement build arrangement.yaml -o out/arrangement.ir.json
tk arrangement diff old.yaml new.yaml
tk arrangement section list arrangement.yaml
tk arrangement section inspect arrangement.yaml chorus
tk arrangement track list arrangement.yaml
tk arrangement init -o arrangement.yaml --bpm 120 --key "C major"
```

Legacy `tk arrange ...` paths are deprecated aliases kept for migration.

```python
from toikhoi_kit.arrangement import Song, load_song, save_song, diff_arrangements

song = Song(name="my-song", bpm=134, key="Db major")
song.add_section("intro", bars=8).add("keys", "pad")
song.add_section("chorus_2", bars=16).add("drums", "sub_bass", "keys", "vocal").automate(
    track="keys", parameter="gain_db", value=-3.0, bar=8.0
)
issues = song.validate()  # empty list = valid
ir = song.to_ir()  # ArrangementIR: start_bar, start_time, tracks, automation
song.automation_for("keys")  # automation points with absolute time in seconds
save_song(song, "arrangement.yaml")
```

`tk arrangement validate` exits 4 on issues (empty/no sections, bad bars, automation
referencing a track not present in that section, duplicate names); the deprecated
`tk arrange validate` alias keeps the old exit 1. `Song` imports no DAW code; the IR is
what a DAW adapter (e.g. Ardour) consumes.

## Mixing

```sh
tk mix gain-stage kick.wav bass.wav keys.wav --target-rms-db -18 --json
tk mix analyze kick.wav bass.wav keys.wav
tk mix balance kick.wav bass.wav keys.wav --output-dir out/balanced
tk mix render kick.wav bass.wav -o out/mix.wav
tk mix sidechain bass.wav --trigger kick.wav --depth-db -6 -o bass_ducked.wav
tk mix automation validate --config automation.yaml
tk mix automation apply bass.wav --config automation.yaml -o bass.auto.wav
```

```python
from toikhoi_kit.mixing import (
    gain_stage,
    apply_gain_stage,
    sidechain_duck,
    apply_automation,
    mix_tracks,
)

gains = gain_stage({"kick": kick, "bass": bass}, target_rms_db=-18.0)  # name -> dB gain
bass_ducked = sidechain_duck(bass, kick, depth_db=-6.0, attack_ms=5.0, release_ms=120.0)
bass_auto = apply_automation(bass_ducked, [(0.0, 0.0), (1.0, -3.0)], parameter="gain_db")
mix = mix_tracks({"kick": kick, "bass": bass_auto}, gains_db=gains)
```

- `sidechain_duck`: binary threshold on trigger peak envelope with smoothed attack/release;
  target length/channels preserved; `depth_db=0` is a copy.
- `apply_automation`: piecewise-linear dB interpolation across the whole buffer; holds first
  and last values.
- `mix_tracks` resamples to the highest input rate and pads channels/lengths; check mono/stereo
  channel placement.

## Mastering and QC

```sh
tk master analyze mix.wav --json
tk master check mix.wav --true-peak-db -1
tk master normalize mix.wav --target-lufs -14 --true-peak-db -1 -o master.wav
tk master limit mix.wav --ceiling-db -1 -o limited.wav
tk master render mix.wav --target-lufs -14 --ceiling-db -1 -o master.wav
tk arrangement validate arrangement.yaml
tk audio check mix.wav
```

Legacy `tk qc audio|waveform|arrangement|session` aliases remain during migration.

```python
from toikhoi_kit.mastering import analyze_master, master, normalize_loudness, limit_peak

before = analyze_master(mix)  # lufs, peak_db, true_peak_db, rms_db, duration, clipping
final = master(mix, target_lufs=-14.0, ceiling_db=-1.0)
final.save("renders/mix_master.wav")
```

Caveats (state these in reports):

- `lufs` falls back to RMS dB for clips under 0.4 s, silent audio or non-finite measurement;
  `true_peak_db` is a 4x oversampled peak estimate.
- `limit_peak` is broadband peak attenuation, not a lookahead limiter.
- `master` is one normalize-then-limit pass; heavy limiting can land below the LUFS target.
  Re-measure after mastering and never overwrite the approved bounce.
- `tk master analyze` reports metrics; `tk master check` exits 4 when clipping or true peak
  exceeds the ceiling; report measured values, don't claim subjective quality.

## Cached pipeline

```yaml
# pipeline.yaml — inputs are resolved relative to this file; outputs under workdir
seed: 42
bpm: 134
key: "Db major"
# vocal: audio/vocals/vocal.wav
chords: [Dbmaj7, Ab, Bbm7, Gbmaj7]
drums:
  preset: bedroom_pop
  bars: 2
  out: renders/drums.wav
arrangement: arrangement.yaml
# mix: renders/mix.wav
```

```sh
tk pipeline validate pipeline.yaml
tk pipeline plan pipeline.yaml
tk pipeline run pipeline.yaml --workdir out
tk pipeline run pipeline.yaml --workdir out --only rhythm.render --force --json
```

Built-in config-driven stages: `vocal.analyze`, `harmony.validate`, `rhythm.render`,
`arrangement.validate`, `mix.qc` (only those whose config keys exist run; `rhythm.render`
depends on `vocal.analyze` when vocal is present). Cache keys combine each stage's
`config_keys`, pipeline seed and upstream keys in `<workdir>/.toikhoi/manifest.json`:
changing drums does not rerun vocal analysis or harmony. Use `Python API`:

```python
from toikhoi_kit.pipeline import Pipeline, Stage, run_pipeline

results = run_pipeline("pipeline.yaml", workdir="out", force=False)
```
