# presets — YAML preset library

## Purpose

Configuration-only presets loaded by the SDK: drum patterns, effect chains, harmony material
and AI prompt templates.

## Ownership

- `presets/drums/*.yaml` — drum patterns (`name`, `bpm`, `bars`, `steps_per_bar`,
  `instruments` step lists) loaded by `rhythm.load_preset`.
- `presets/effects/chains.yaml` — effect chain presets.
- `presets/harmony/common.yaml` — common harmony progressions.
- `presets/prompts/templates.yaml` — provider prompt templates with `{instrument}`, `{style}`,
  `{bpm}`, `{key}`, `{bars}`, `{detail}` placeholders.

## Local Contracts

- Presets are configuration only: never put song names, vocal files, absolute paths,
  project-specific BPMs/keys or Ardour session names here.
- Presets must stay schema-compatible with the loading module (`rhythm/presets.py`, etc.).
- Keep names stable; code and tests reference them by name (e.g. `bedroom_pop`, `half_time`).

## Work Guidance

- Add a new preset as a YAML file matching its neighbours; do not add code paths in presets.

## Verification

- `uv run pytest tests/test_rhythm.py` (drum presets)
- Confirm any preset loader test covering the changed area passes.

## Child DOX Index

None.
