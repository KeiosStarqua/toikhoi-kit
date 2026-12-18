# Algorithms and heuristics

This page records what each module actually computes, including heuristics that need human
confirmation. Thresholds live in the source and are covered by synthetic tests; calibrate on
real material before treating results as decisions.

## DSP (`toikhoi_kit.dsp`)

- **Filters**: Butterworth `scipy.signal.butter` + `sosfilt` (order 4 default).
- **Compressor**: short-window RMS level estimate, static gain curve (threshold/ratio), smoothed
  attack/release envelope, optional makeup gain. Not a lookahead mastering compressor.
- **Limiter**: peak ceiling scaling (`limit`) — broadband gain, no lookahead/true-peak handling.
- **Reverb**: deterministic convolution with a seeded exponentially decaying noise impulse
  response; `seed` makes renders repeatable.
- **Detect**: clipping threshold dB, silence intervals below threshold for a minimum duration,
  transients via librosa onset detection.
- **`Chain`**: sequential effect application; each class wraps the matching function.

## Analysis (`toikhoi_kit.analysis`)

- Tempo/beats: `librosa.beat.beat_track` on mono audio.
- Key: chroma + Krumhansl-Schmuckler major/minor profiles, flat note names (`Db major`).
- Spectral centroid/flatness and RMS curves are frame-wise; `analyze` aggregates them with
  `AudioBuffer.info()`.

## Vocal (`toikhoi_kit.vocal`)

- Pitch contour: `librosa.pyin`, 65–1000 Hz, 22050 Hz default; unvoiced frames are `NaN` with
  `voiced=False`.
- Energy curve: RMS dB per frame.
- Phrases: regions split by silence gaps (threshold derived from track RMS, default gap 0.25 s).
- Breath candidates: spectral flatness > 0.30 in the 200–3800 Hz band.
- High-intensity regions combine energy percentile (60%) and voiced pitch (40%) with threshold
  0.65; loud unvoiced noise is not flagged. **Confirm suspected screams by listening** before
  applying mix automation.
- `bpm`/`key` passed to `VocalAnalyzer.analyze` are recorded, not estimated.

### Vocal beat alignment (`toikhoi_kit.vocal.alignment`)

P1-P4 only: onset detection, grid phase, drift diagnosis and report (no audio correction yet).

- Subdivision is a note value (`4`, `8`, `16`, `32`); grid step is `60 / bpm / (subdivision / 4)`.
  Grid phase is estimated within one subdivision only; beat 1 of a bar needs a separate downbeat
  or reference anchor.
- Features at 5 ms hop (`sr=24000`, `hop=120`): STFT spectral flux, positive RMS rise and
  reliable pYIN pitch change (>= 0.5 semitone, active + voiced frames only), normalized and
  combined as `0.5*flux + 0.3*energy + 0.2*pitch`. Peaks use a 0.12 threshold, 50 ms minimum
  spacing, breath rejection (flatness > 0.35 with low local voicing and no pitch change), and an
  RMS rising-edge refinement for energy-driven onsets.
- Phase: 512 candidate phases, weighted Huber loss (delta 25% of step), confidence weights from
  onset detection; positive residual means the onset is late relative to the grid.
- Timing diagnosis: deterministic RANSAC (200 pair hypotheses, fixed seed, 35 ms inlier
  tolerance) fits `onset - grid = rate * t + intercept`; `time_scale = 1 - rate`,
  `drift_ms_per_min = rate * 60000`. Flags: `global_offset` (>= 20 ms; includes the estimated
  grid phase offset), `tempo_drift` (>= 25 ms across the analysed span),
  `local_timing_error` (outlier or residual p95 >= 40 ms). Thresholds are keyword arguments and
  synthetic-test calibrated; verify on real vocal takes before relying on the diagnosis.
- P5-P10 additions: anchors (`phrase_start`, `stressed_syllable`, `note_attack`, `word_start`,
  `weak_syllable`; protected sustained/vibrato/breath regions), constrained monotonic DP matching
  (skip anchor 2*confidence, skip grid 0.05, max shift 150 ms), downbeat/tempo candidates
  (`0.45 Sp + 0.30 Sa + 0.25 Sr`, multiple candidates, never assumes first phrase is beat 1),
  adaptive groove quantization (presets natural/bedroom-pop/indie-pop/rnb/pop/tight), strategy
  selection, immutable plan validation, transactional Ardour edits, and QC (median <= 25 ms,
  p95 <= 60 ms, pitch <= 10 cents, zero clipping/boundary clicks, stretch 0.90–1.10).
- Ardour grid comes from the session tempo/meter map (piecewise constant; ramps rejected).
  Standalone `apply` bakes global shift by padding/trimming; DAW apply moves region positions for
  shifts and writes new pitch-preserving sources for stretch/local warp. Rubber Band CLI is not
  installed on the dev machine, so stretching uses the librosa phase-vocoder fallback; verify
  `RubberBandBackend` flags when the binary is available.

## Theory (`toikhoi_kit.theory`)

- Chords parsed from symbols with qualities maj, m/min, maj7, m7, 7, m7b5, dim, dim7, aug,
  sus2, sus4, 6, m6, add9; roots can be flat or sharp.
- `validate_progression`: `ok` is false only when a chord cannot be parsed; non-diatonic chords
  are marked `diatonic=False` with warning issues.
- `suggest_chords`: diatonic patterns (I-V-vi-IV, vi-IV-I-V, I-vi-IV-V, ii-V-I-I), spelled in
  the engine key and cycled/truncated to `bars`.
- `generate_bassline`: chord roots (or root-fifth/pulse patterns) in the requested octave.
- `generate_voicings`: closed-position chord tones with inversion.
- `detect_dissonance`: melody notes conflicting with chord/key tones.

## Rhythm & synthesis (`toikhoi_kit.rhythm`, `toikhoi_kit.synthesis`)

- Drum patterns are step lists per instrument; steps map to beats via
  `step * beats_per_bar / steps_per_bar`.
- `humanize` is deterministic and non-mutating (returns a copy); timing and velocity are drawn
  from a seeded NumPy RNG per note in deterministic event order.
- Synthesis is offline additive/subtractive NumPy: sine/saw/square/noise + ADSR; drum one-shots
  are synthesized impulses/noise envelopes. No samples are required for `pattern.render()`.

## Samples (`toikhoi_kit.samples`)

- Chop modes: `bars` (full windows at target BPM, trailing partial dropped), `equal` (`count`
  near-equal slices), `transients` (onset boundaries with minimum length).
- Instrument classifier is a lightweight heuristic (transient density, spectral centroid,
  duration): drums / bass / vocal / other.
- `validate` flags peak above −0.1 dBFS, RMS below −60 dBFS, duration under 50 ms, non-finite
  samples, and metadata/sample-rate mismatch.
- Registry writes are atomic (temp file + replace); search is case-insensitive over metadata,
  tags and extra fields.

## Arrangement, mixing, mastering

- `Song` -> `ArrangementIR`: sequential `start_bar`, `start_time` from `TempoMap`, unique track
  list, automation with absolute times.
- `gain_stage`: per-track gain to target RMS, clamped to sane bounds, silent tracks unchanged.
- `sidechain_duck`: trigger peak envelope with threshold, attack/release smoothing, depth in dB;
  target length/channels preserved.
- `apply_automation`: piecewise-linear gain dB interpolation with held endpoints.
- `lufs`: pyloudnorm integrated loudness; clips shorter than 0.4 s, silent or non-finite fall
  back to RMS dB.
- `true_peak_db`: 4× `resample_poly` peak estimate.
- `master`: normalize loudness then peak-limit; one pass, so heavy limiting can leave LUFS
  below target.

## Lyrics (`toikhoi_kit.lyrics`)

- AudioShake `alignment`/`transcription` raw JSON is preserved as `provider.raw.json`; the
  normalizer accepts common `results.<model>`, `lines`/`segments` and `words`/`tokens` shapes and
  stores integer milliseconds. Missing provider timestamps remain `None` (reported by validation).
- Local ACE-Step Transcriber (`local`/`acestep-transcriber`) returns Markdown (`# Languages`,
  `# Lyrics`, section tags) without timestamps. The provider keeps the raw Markdown under
  `provider.raw.json.raw_output`, parses lyric/section lines as untimed lines, and uses the
  model-reported language when `--language auto`.
- Cache key is SHA-256 of audio bytes + provider + model + language + schema version; job
  reservation uses a SQLite `BEGIN IMMEDIATE` transaction. Active remote tasks are resumed by
  stored `remote_task_id`; ambiguous submissions become `submission_unknown` and are not retried
  automatically. Query-time filters do not call the provider.
- `build_phrases` groups timed words (or lines when no word times exist) on pauses greater than
  `pause_threshold_ms` (default 300 ms). `find_gaps` reports only between-phrase silence gaps.
- `infer_sections` is a repeated-contiguous-line-block heuristic over normalized text and marks
  every result `inferred: true`; it does not decide verse/chorus or claim confidence. Lyric
  coverage is the union of timed word/line intervals divided by `duration_ms`.

## Providers and Ardour

- Mozart adapter follows the REST protocol verified in the companion music project:
  `POST /songs`, `POST /jobs/wait`, `POST /songs/{id}/download`, retries bounded by deadline
  with the same idempotency key; jobs persist in a `JobStore` with secrets stripped.
- `LocalProvider` is deterministic offline synthesis for tests/pipelines.
- Ardour adapter is read-only XML inspection plus `ardour9-export` rendering; no session XML
  editing or track mutation.
