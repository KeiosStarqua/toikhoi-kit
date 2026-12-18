# docs — project documentation

## Purpose

Durable user and contributor documentation for the SDK.

## Ownership

- `docs/architecture/overview.md` — layer diagram and architecture rules.
- `docs/api/README.md` — public Python API and CLI overview.
- `docs/algorithms/README.md` — what each module computes, including heuristics and thresholds
  that need human confirmation.
- `docs/guides/development.md` — dev setup, pipeline config format, Ardour workflow.
- `docs/specifications/tk-pack-v1.md` — TK Pack v1 manifest/collection/sample, catalog and CLI contract.
- `docs/guides/creating-packs.md`, `docs/guides/consuming-packs.md` — authoring and agent/human pack workflows.
- `docs/guides/ardour-live-control-roadmap.md` — live Ardour control roadmap (send-only OSC and config commands implemented; Lua feedback/RPC proposed).

## Local Contracts

- Docs describe stable contracts and current behavior, not history or diary entries.
- `docs/algorithms/README.md` must stay honest about heuristics (e.g. thresholds are covered by
  synthetic tests, calibrate on real material before treating results as decisions).
- Keep public API docs in sync with module `__init__.py` re-exports and `tk` subcommands.
- No song-specific values, private paths or secrets.

## Work Guidance

- Update the owning doc when contracts, CLI commands, architecture rules or algorithm behavior
  change. Cross-check against source before editing.

## Verification

None.
