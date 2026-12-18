# examples — runnable examples and sample configs

## Purpose

Small runnable demonstrations of the SDK and sample YAML configs for arrangement, song and
pipeline workflows.

## Ownership

- `quickstart.py` — SDK walkthrough (run from repo root with `uv run python examples/quickstart.py`).
- `arrangement.yaml`, `song.yaml` — arrangement config samples.
- `pipeline.yaml` — pipeline config sample.
- `sample-pack/` — synthetic metadata-only TK Pack v1 example (`pack.toml`, collections, README).

## Local Contracts

- Examples must stay runnable against the current public API.
- Use relative paths inside the repo/project; no machine-specific absolute paths or secrets.
- Example configs must remain valid for their loaders (`load_song`, pipeline config parsing).

## Work Guidance

- Update examples when a public API or config schema they exercise changes.

## Verification

None.
