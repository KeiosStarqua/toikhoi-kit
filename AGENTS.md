# DOX framework

- DOX is highly performant AGENTS.md hierarchy installed here
- Agent must follow DOX instructions across any edits

## Core Contract

- AGENTS.md files are binding work contracts for their subtrees
- Work products, source materials, instructions, records, assets, and durable docs must stay understandable from the nearest applicable AGENTS.md plus every parent AGENTS.md above it

## Read Before Editing

1. Read the root AGENTS.md
2. Identify every file or folder you expect to touch
3. Walk from the repository root to each target path
4. Read every AGENTS.md found along each route
5. If a parent AGENTS.md lists a child AGENTS.md whose scope contains the path, read that child and continue from there
6. Use the nearest AGENTS.md as the local contract and parent docs for repo-wide rules
7. If docs conflict, the closer doc controls local work details, but no child doc may weaken DOX

Do not rely on memory. Re-read the applicable DOX chain in the current session before editing.

## Update After Editing

Every meaningful change requires a DOX pass before the task is done.

Update the closest owning AGENTS.md when a change affects:

- purpose, scope, ownership, or responsibilities
- durable structure, contracts, workflows, or operating rules
- required inputs, outputs, permissions, constraints, side effects, or artifacts
- user preferences about behavior, communication, process, organization, or quality
- AGENTS.md creation, deletion, move, rename, or index contents

Update parent docs when parent-level structure, ownership, workflow, or child index changes. Update child docs when parent changes alter local rules. Remove stale or contradictory text immediately. Small edits that do not change behavior or contracts may leave docs unchanged, but the DOX pass still must happen.

## Hierarchy

- Root AGENTS.md is the DOX rail: project-wide instructions, global preferences, durable workflow rules, and the top-level Child DOX Index
- Child AGENTS.md files own domain-specific instructions and their own Child DOX Index
- Each parent explains what its direct children cover and what stays owned by the parent
- The closer a doc is to the work, the more specific and practical it must be

## Child Doc Shape

- Create a child AGENTS.md when a folder becomes a durable boundary with its own purpose, rules, responsibilities, workflow, materials, or quality standards
- Work Guidance must reflect the current standards of the project or user instructions; if there are no specific standards or instructions yet, leave it empty
- Verification must reflect an existing check; if no verification framework exists yet, leave it empty and update it when one exists

Default section order:
- Purpose
- Ownership
- Local Contracts
- Work Guidance
- Verification
- Child DOX Index

## Style

- Keep docs concise, current, and operational
- Document stable contracts, not diary entries
- Put broad rules in parent docs and concrete details in child docs
- Prefer direct bullets with explicit names
- Do not duplicate rules across many files unless each scope needs a local version
- Delete stale notes instead of explaining history
- Trim obvious statements, repeated rules, misplaced detail, and warnings for risks that no longer exist

## Closeout

1. Re-check changed paths against the DOX chain
2. Update nearest owning docs and any affected parents or children
3. Refresh every affected Child DOX Index
4. Remove stale or contradictory text
5. Run existing verification when relevant
6. Report any docs intentionally left unchanged and why

## User Preferences

When the user requests a durable behavior change, record it here or in the relevant child AGENTS.md

### Project Rules (toikhoi-kit)

**toikhoi-kit** is a standalone, song-agnostic Music Production SDK (Python 3.12, managed by `uv`).
The package is `toikhoi_kit`, the CLI is `tk`. Never hardcode a song, vocal file, BPM, key,
chord progression, Ardour session name or absolute local path in SDK code or presets.

- Do not run the full/heavy test suite on the laptop. GitHub Actions CI runs the full suite,
  lint, typecheck and build on every push/PR; push and verify CI there.
- Locally run only targeted tests for the area you changed:
  `uv run pytest tests/test_<area>*.py`; CLI with `uv run tk ...`; lint/format checks with
  `uv run ruff check src tests` and `uv run ruff format --check src tests` (format with
  `uv run ruff format src tests`).
- CI/CD lives in `.github/workflows/`: `ci.yml` runs lint, typecheck, pytest and `uv build` on
  push/PR; `release.yml` runs verify, build, PyPI trusted publishing (environment `pypi`) and a
  GitHub Release on `v*` tags.
- Install or refresh the `tk` CLI (including after CLI changes) with `just install`
  (`uv tool install --force --editable .`); do not use ad-hoc install commands.
- Do not edit `pyproject.toml` / `uv.lock` unless you are the lead; ask for dependencies.
- All audio uses `toikhoi_kit.core.AudioBuffer`: float32, shape `(channels, frames)`,
  non-destructive processing (methods return new buffers).
- Do not write to source audio; outputs go to caller-specified paths.
- Deterministic algorithms accept/use an explicit `seed`; default seeds are fixed.
- Module folders use `__init__.py` re-exports for their public API.
- Keep APIs typed, small and documented (one-line docstrings are enough for trivial code).
- Each module ships unit tests under `tests/` using synthetic audio fixtures only.
- No network calls in tests: mock providers/DAW commands.
- Do not add heavy AI deps (`torch`, `demucs`, ...) at import time; keep them optional
  (`[project.optional-dependencies].ai`).
- Other agents may be editing sibling folders in the same workspace. Touch only files you own.
- When asked to commit/merge a branch, do it end-to-end automatically without asking: commit
  pending work, merge into `main`, resolve conflicts, verify, push to `origin/main`, and delete
  the merged branch.
- Keep tests fast (<5 s each) with short synthetic audio (0.5–2 s, 8–16 kHz where possible;
  48 kHz for timing-critical tests) so the full GitHub Actions suite stays quick.
- Do not leave scratch files in the repo.
- This repo does not use loop engineering / LOOP.mdc / issue-tracker progress reporting.

Core runtime dependencies: numpy, scipy, soundfile, soxr, librosa, pyloudnorm, pedalboard,
music21, pretty_midi, mido, typer, rich, pydantic, pyyaml, httpx. Dev: pytest, hypothesis, ruff,
mypy.

### Architecture Principles

Code follows **Clean Architecture**: dependencies point inward (entities → use cases → adapters → frameworks). Business rules never depend on UI, DB, or framework details.

#### SOLID

- **S**: One reason to change per module
- **O**: Extend behavior with new types, not edits to stable code
- **L**: Subtypes must honor base contracts
- **I**: Small, role-specific interfaces
- **D**: Inner layers depend on abstractions, not concrete frameworks

#### Frontend: feature layer

Organize by feature under `features/<name>/` (components, hooks, api, types). Features may import `shared/`; `shared/` never imports features. Export only the public surface via `index.ts`.

#### Deep modules

Prefer modules with **simple interfaces and substantial hidden complexity**. Avoid shallow pass-through wrappers. Split only when a module hides real complexity — not to hit arbitrary file-size limits.

#### Design patterns

Use GoF patterns when they match a recurring problem — not for decoration. Catalog: https://refactoring.guru/design-patterns/catalog

#### UI design: Apple HIG

Design every UI against the [Apple Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/) and its eight [design principles](https://developer.apple.com/design/human-interface-guidelines/design-principles): Purpose, Agency, Responsibility, Familiarity, Flexibility, Simplicity, Craft, Delight. Get people straight to the task, make actions reversible, give clear feedback, explain every permission and data use, keep visuals and interactions consistent, and treat accessibility as a requirement from the start. Before building or reviewing a screen, read the matching [Foundations](https://developer.apple.com/design/human-interface-guidelines/foundations), [Patterns](https://developer.apple.com/design/human-interface-guidelines/patterns), and [Components](https://developer.apple.com/design/human-interface-guidelines/components) pages and follow their best practices. On Apple platforms, also follow each page's platform considerations and prefer system components. On other platforms, do not copy Apple-only conventions that conflict with the host platform. Icons stay on Phosphor (below).

#### UI icons

Use [Phosphor Icons](https://github.com/phosphor-icons/homepage#phosphor-icons) for every icon in the UI. Pick the official package for the stack (React: `@phosphor-icons/react`, Vue: `@phosphor-icons/vue`, web: `@phosphor-icons/web`, or the matching port). Do not mix in another icon set.

## Child DOX Index

- [`.github/AGENTS.md`](.github/AGENTS.md) — GitHub Actions CI/CD workflows and release contracts.
- [`src/toikhoi_kit/AGENTS.md`](src/toikhoi_kit/AGENTS.md) — SDK package layout, module ownership and public API contracts.
- [`tests/AGENTS.md`](tests/AGENTS.md) — unit test conventions, synthetic fixtures and verification commands.
- [`presets/AGENTS.md`](presets/AGENTS.md) — YAML preset library rules and schemas.
- [`docs/AGENTS.md`](docs/AGENTS.md) — architecture, API, algorithm and development documentation rules.
- [`examples/AGENTS.md`](examples/AGENTS.md) — runnable usage examples and sample configs.
- [`web/AGENTS.md`](web/AGENTS.md) — Studio Noir Vue/Tailwind frontend source, demo assets and single-file template build.

Root owns `benchmarks/`, `schemas/`, `pyproject.toml`, `justfile`, `README.md`, `.github/` and this DOX rail.
