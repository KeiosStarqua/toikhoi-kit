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

- Run tests with `uv run pytest`; CLI with `uv run tk ...`; lint with `uv run ruff check src tests`.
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
- Run tests with `uv run pytest tests/test_<area>*.py`. Keep tests fast (<5 s each) with short
  synthetic audio (0.5–2 s, 8–16 kHz where possible; 48 kHz for timing-critical tests).
- Do not leave scratch files in the repo.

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

### Live progress reporting

Whenever an agent works on a task, it keeps the task's issue on the repo's issue tracker current **while it runs**, not only when it finishes. The tracker is the one in `.cursor/loop.jsonc` (`issueTracker`: `linear` or `itsaplan`; see `.cursor/rules/LOOP.mdc` for projects, statuses, and the default project).

- **Find the issue first.** Work on an existing issue, or create one in the default project before starting. Keep its status truthful (`In Progress` while working, per `LOOP.mdc`).
- **Write to the tracker with the tracker's tools.** Linear: `save_comment`. itsaplan: `add_comment` (edit a previous one with `update_comment`). Edit a single running "Agent status" comment in place when the tool supports it; post a new comment for milestones, blockers, and completion so the owner is notified.
- **Report at these moments:** (1) task started and the plan in one or two lines; (2) each phase change (plan → implement → verify → PR); (3) before every long command; (4) while a long command runs; (5) after every long command; (6) when blocked, failing, or waiting on the owner; (7) done, with PR/commit links and the result.
- **Long commands** (builds, test suites, installs, deploys, migrations, generation jobs: anything expected to exceed ~30 seconds):
  - Before: comment the exact command, why, and the expected duration.
  - Run it with a timeout and non-interactively (`timeout 300 … < /dev/null`), or in the background with output redirected to a log file. Never leave a foreground or watch-mode process hanging.
  - During: update the status at least every ~5 minutes (or per phase) with elapsed time and the log tail. Never go silent.
  - After: comment exit code, duration, and the key lines of output. On failure, quote the error and state the next step.
- **Keep comments short and safe:** state, evidence, next step. Never post secrets, tokens, or full logs; link or summarize instead.
- If the tracker is unreachable, say so in the chat, keep working, and post the missed updates as soon as it is back.

## Child DOX Index

- [`src/toikhoi_kit/AGENTS.md`](src/toikhoi_kit/AGENTS.md) — SDK package layout, module ownership and public API contracts.
- [`tests/AGENTS.md`](tests/AGENTS.md) — unit test conventions, synthetic fixtures and verification commands.
- [`presets/AGENTS.md`](presets/AGENTS.md) — YAML preset library rules and schemas.
- [`docs/AGENTS.md`](docs/AGENTS.md) — architecture, API, algorithm and development documentation rules.
- [`examples/AGENTS.md`](examples/AGENTS.md) — runnable usage examples and sample configs.

Root owns `benchmarks/`, `pyproject.toml`, `justfile`, `README.md` and this DOX rail.
