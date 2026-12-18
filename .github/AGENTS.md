# .github — GitHub Actions CI/CD

## Purpose

Hosted verification and release automation for the public `toikhoi-kit` repository.

## Ownership

- `workflows/ci.yml` — push to `main` and pull requests: `ruff` check/format, `mypy`, full
  `pytest` suite, and `uv build` artifact.
- `workflows/release.yml` — `v*` tags: verify checks, build sdist/wheel, publish to PyPI via
  trusted publishing (environment `pypi`), and create a GitHub Release.

## Local Contracts

- Full/heavy tests run on GitHub Actions, not the laptop.
- Workflows use `uv` with `uv.lock` (`uv sync --frozen`); do not bypass the lockfile.
- Hidden job secrets are not needed in CI checks; PyPI publishing uses OIDC trusted publishing,
  configured on PyPI for this repo and the `release.yml` workflow with environment `pypi`.
- Release version in `pyproject.toml` must match the pushed tag (`vX.Y.Z`).
- Keep actions pinned to maintained major versions and keep job timeouts.

## Work Guidance

- Keep CI checks aligned with `justfile` verification commands.
- Update the root `AGENTS.md` CI/CD bullet and `docs/guides/development.md` when workflows change.
- Test workflow changes on a branch/PR before tagging a release.

## Verification

- GitHub Actions CI green on the pushed commit/PR.
- For release changes, a dry run on a non-release branch and a `v*` tag check in Actions.

## Child DOX Index

None.
