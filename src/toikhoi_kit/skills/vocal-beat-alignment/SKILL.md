---
name: vocal-beat-alignment
description: "Align vocals to or fit a beat grid from vocals with toikhoi-kit (tk CLI): read the real Ardour tempo map and track regions, analyze timing and drift, create a deterministic correction plan, dry-run, apply non-destructively with backup, verify with QC, and restore. Use before arranging beats or when vocal timing is off-grid."
---

# Vocal beat alignment (DAW-aware)

The SDK owns all DSP, timing math, matching, strategy and QC. Agents call `tk`, read the JSON
envelope, and follow the deterministic workflow. Never calculate timing offsets by hand and never
edit `.ardour` XML manually.

## Inspect the real session grid

```sh
tk daw ardour grid inspect v1 --subdivision 16 --json
tk daw ardour track alignment analyze v1 Vocal --json
```

`grid inspect` reads the Ardour tempo/meter map (piecewise constant tempos; tempo ramps are
rejected explicitly). `analyze` resolves region positions and source offsets, renders the vocal
on the session timeline and compares detected anchors against that fixed DAW grid, not a freshly
estimated phase.

## Direction A — Vocal-to-Grid (fix an existing beat grid)

```sh
# Structured diagnosis (onsets, matches, flags, confidence, timing metrics)
tk daw ardour track alignment analyze v1 Vocal --subdivision 16 --json

# Deterministic plan (no audio or session changes)
tk daw ardour track alignment plan v1 Vocal \
  --preset indie-pop --output alignment.json --json

# Preview operations without touching the session
tk daw ardour track alignment apply v1 Vocal \
  --plan alignment.json --dry-run --json

# Apply with backup (default) — refuses stale fingerprints, locked regions and MANUAL_REVIEW
tk daw ardour track alignment apply v1 Vocal \
  --plan alignment.json --backup --json

# Verify timing/audio QC; exits 4 when QC fails
tk daw ardour track alignment check v1 Vocal --json

# Roll back to the latest backup if QC fails
tk daw ardour track alignment restore v1 Vocal --json
```

Unified preview-first command:

```sh
tk daw ardour track alignment run v1 Vocal --preset indie-pop --json
tk daw ardour track alignment run v1 Vocal --preset indie-pop --apply --json
```

`run` only plans/previews unless `--apply` is passed. Default outcomes:

| Analysis result | Strategy | Action |
| --- | --- | --- |
| `on_grid` / errors inside deadband | `NOOP` | No change |
| `global_offset` | `SHIFT_REGION` | Move region position only (no waveform change) |
| `tempo_drift` | `GLOBAL_STRETCH` | Pitch-preserving stretch |
| `local_timing_error` | `LOCAL_WARP` | Constrained local warp |
| `mixed` | `COMPOSITE` | Shift/stretch then re-analyze and local correction |
| Low confidence / ambiguous / few anchors | `MANUAL_REVIEW` | Stop and ask a human |

Presets: `natural`, `bedroom-pop`, `indie-pop`, `rnb`, `pop`, `tight`. `--strength` overrides
the preset (0..1, default 0.65); default `strength` leaves natural human timing.

## Direction B — Grid-to-Vocal (vocal first, propose beat grid)

```sh
tk daw ardour track alignment fit-grid v1 Vocal --json
tk vocal alignment fit-grid vocal.wav --bpm 108 --json
```

Returns BPM/tempo candidates and downbeat candidates with scores, `ambiguous` and
`recommended_action`. Do not assume the first phrase start is the downbeat, and do not force a
grid when `ambiguous` is true — review candidates or ask a human.

## Standalone WAV commands

```sh
tk vocal alignment analyze vocal.wav --bpm 108 --subdivision 16 --json
tk vocal alignment anchors vocal.wav --json
tk vocal alignment match vocal.wav --bpm 108 --json
tk vocal alignment plan vocal.wav --bpm 108 --preset indie-pop -o alignment.json --json
tk vocal alignment apply vocal.wav --plan alignment.json -o vocal-aligned.wav --json
tk vocal alignment check vocal-aligned.wav --bpm 108 --json
tk vocal alignment fit-grid vocal.wav --json
tk vocal alignment doctor --json
```

## Safety rules

- Never overwrite source audio; corrected audio is written to new files and originals stay intact.
- Always keep the automatic backup (`backup-001`, ... under `.toikhoi/alignment/backups/`); restore
  if QC fails or if any `apply` step fails.
- Never apply a `MANUAL_REVIEW` plan or an ambiguous grid automatically.
- A stale plan (session XML fingerprint changed since planning) must be rejected; re-plan.
- If Rubber Band CLI is missing, the engine reports a dependency error rather than pretending
  pitch-preserving warp succeeded.
- QC failure exits 4; roll back and report the failing metric instead of claiming success.
