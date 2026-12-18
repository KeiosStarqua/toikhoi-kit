# tests — unit test suite

## Purpose

Unit tests for every `toikhoi_kit` module, using synthetic audio fixtures only.

## Ownership

Owns all `tests/test_*.py` files. Test files are named after the module area they cover
(`test_core.py`, `test_dsp.py`, `test_ardour.py`, ...).

## Local Contracts

- pytest (`testpaths = ["tests"]`, `addopts = "-q"`).
- Use synthetic audio fixtures only; no real songs, vocals or session files.
- No network calls: mock providers and DAW commands.
- Keep tests fast (<5 s each) with short synthetic clips (0.5–2 s, 8–16 kHz where possible;
  48 kHz for timing-critical timing tests).
- Deterministic tests fix seeds explicitly where randomness is involved.
- Never leave scratch files in the repo; write temporary outputs to `tmp_path`.

## Work Guidance

- Add or update tests alongside any module change.
- Prefer one focused test file per area; test public API through module `__init__` re-exports.

## Verification

- Full suite verification happens in GitHub Actions (`ci.yml` on push/PR); do not run the
  full/heavy suite on the laptop.
- Local focused checks for the changed area: `uv run pytest tests/test_<area>*.py`.

## Child DOX Index

None.
