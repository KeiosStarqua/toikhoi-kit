---
name: tk-vocal-harmony
description: "Analyze vocals and harmony with toikhoi-kit (tk CLI / toikhoi_kit SDK): vocal pitch contour, phrases, breath and high-intensity regions, chord progression validation, chord suggestions, basslines, voicings, melody analysis, and MIDI export/read. Use for vocal analysis, harmony validation, melody/bassline work, or MIDI generation."
---

# Vocal and harmony with toikhoi-kit

## Vocal analysis

```sh
tk vocal analyze vocal.wav --bpm 134 --key "Db major" --json
tk vocal detect phrase vocal.wav
tk vocal detect pitch vocal.wav
tk vocal detect intensity vocal.wav
tk vocal detect breath vocal.wav
tk vocal detect silence vocal.wav
```

Legacy `tk vocal phrases|pitch|intensity` aliases remain during migration.

SDK:

```python
from toikhoi_kit.vocal import VocalAnalyzer

report = VocalAnalyzer.analyze("vocal.wav", bpm=134, key="Db major")
for phrase in report.phrases:
    print(phrase.start, phrase.end)
for region in report.high_intensity_regions:
    print(region.start, region.end, region.score)
data = report.to_dict()
```

`VocalReport` fields: `pitch_contour` (`.time`, `.hz` with NaN on unvoiced, `.midi`,
`.voiced`), `energy_curve` (`.time`, `.rms_db`), `phrases`, `breath_regions`,
`silence_regions`, `high_intensity_regions`, `suggested_sections` (`start`, `end`,
`suggestion`, `reason`), `duration`, `bpm`, `key`.

How the heuristics work (verify before mixing):

- Pitch is `librosa.pyin` 65–1000 Hz at 22050 Hz by default; unvoiced frames are NaN.
- Phrases split at silence gaps (default `min_silence=0.25` s).
- Breath candidates are high spectral flatness (200–3800 Hz) regions.
- High-intensity combines RMS percentile (60%) and voiced pitch (40%) at threshold 0.65 —
  loud unvoiced noise is not flagged. Treat flagged regions as candidates for density/EQ
  automation, not as proof of screams.
- `bpm`/`key` passed to `analyze` are recorded, not estimated.

To analyze only a section, load and trim first:
`VocalAnalyzer.analyze(AudioBuffer.load("vocal.wav").trim(30, 60), bpm=134, key="Db major")`.

## Harmony

```sh
tk harmony validate chords.yaml --key "Db major" --json
tk harmony validate --chords "Db, Ab, Bbm, Gb" --key "Db major"
tk harmony suggest --key "C major" --bars 4
tk harmony chord inspect Dbmaj7
tk harmony chord list
tk harmony transpose --chords "C, G, Am, F" --key "C major" --to-key "Db major"
tk harmony voicing generate Bbm7 --inversion 1 --octave 4 --json
tk harmony bassline generate --progression "Db, Ab, Bbm, Gb" \
  --key "Db major" --bpm 134 --pattern roots -o bass.mid
tk harmony melody analyze melody.mid --key "Db major" --json
```

`chords.yaml` may be a list or `{key: "C major", chords: [...]}`.

```python
from toikhoi_kit.theory import HarmonyEngine
from toikhoi_kit.midi import Note, write_midi, read_midi

engine = HarmonyEngine(key="Db major", bpm=134)
report = engine.validate_progression(["Dbmaj7", "Ab", "Bbm7", "Gbmaj7"])
assert report.ok
for item in report.items:
    print(item.symbol, item.degree_label, item.diatonic, item.notes, item.issues)

progression = engine.suggest_chords(bars=4)
bass = engine.generate_bassline(progression, bars_per_chord=1, octave=2, pattern="roots")
voicing = engine.generate_voicings("Bbm7", inversion=1, octave=4)
other_key = engine.transpose("C major")
```

Key facts:

- Supported chord qualities: `maj`, `m`/`min`, `maj7`, `m7`, `7`, `m7b5`, `dim`, `dim7`,
  `aug`, `sus2`, `sus4`, `6`, `m6`, `add9`, with flat/sharp roots.
- `validate_progression` sets `ok=False` only for unparseable symbols; non-diatonic chords
  are valid with `diatonic=False` and warning `issues`.
- `generate_bassline` returns beat-based `toikhoi_kit.midi.Note(start, duration, pitch,
  velocity)` notes (start/duration in quarter-note beats). `octave=2` maps C to MIDI 36.
- `generate_voicings(chord, inversion, octave)` returns MIDI pitches.
- `analyze_melody` accepts a MIDI path, `Note` list, or `(start, duration, pitch)` tuples.
- `detect_dissonance(melody_notes, chord)` returns conflict dicts; review them musically
  before changing notes.

## MIDI I/O and CLI

```sh
tk midi inspect bass.mid --json
tk midi validate bass.mid
tk midi create --config notes.yaml -o melody.mid
```

`notes.yaml` is a mapping `{bpm, name, drum, program, channel, ticks_per_beat, notes:
[{start, duration, pitch, velocity}]}` with beat-based start/duration.

```python
write_midi("bass.mid", bass, bpm=134, program=33, ticks_per_beat=960)
clip = read_midi("bass.mid")  # clip.bpm, clip.notes, clip.ticks_per_beat
```

Drums written with `write_midi(..., is_drum=True)` use MIDI channel 10.

## Rules

- Keep analysis artifacts near the project (`analysis/`) and write outputs to new files.
- Report actual values (phrase times, chord flags, MIDI note counts) rather than guessing.
- Confirm harmonic suggestions against the song's melody and key with a human check.
