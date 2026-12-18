set shell := ["bash", "-euo", "pipefail", "-c"]

default: test

sync:
    uv sync

test:
    uv run pytest

lint:
    uv run ruff check src tests

fmt:
    uv run ruff format src tests

typecheck:
    uv run mypy src/toikhoi_kit

cli *args:
    uv run tk {{args}}

.PHONY: default sync test lint fmt typecheck cli
