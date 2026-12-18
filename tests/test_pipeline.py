"""Tests for the staged pipeline cache (module-level integration tests come later)."""

import pytest

from toikhoi_kit.pipeline import Pipeline, Stage


def test_stages_run_in_order_and_cache(tmp_path):
    calls = []

    def produce(cfg, wd):
        calls.append("produce")
        return {"value": cfg["seed_value"]}

    def consume(cfg, wd):
        calls.append("consume")
        return {"value": cfg["seed_value"] + 1}

    stages = [
        Stage("produce", produce, config_keys=("seed_value",)),
        Stage("consume", consume, depends_on=("produce",), config_keys=("seed_value",)),
    ]
    p = Pipeline(stages, tmp_path, {"seed_value": 1, "unrelated": 0}, seed=7)

    first = p.run()
    assert [r.status for r in first] == ["ran", "ran"]
    assert [r.result["value"] for r in first] == [1, 2]
    assert calls == ["produce", "consume"]

    second = p.run()
    assert [r.status for r in second] == ["cached", "cached"]
    assert calls == ["produce", "consume"]

    # Changing an unrelated config key must not invalidate either stage.
    p2 = Pipeline(stages, tmp_path, {"seed_value": 1, "unrelated": 999}, seed=7)
    assert [r.status for r in p2.run()] == ["cached", "cached"]

    # Changing the upstream input invalidates both stages, downstream via dependency key.
    p3 = Pipeline(stages, tmp_path, {"seed_value": 5, "unrelated": 999}, seed=7)
    res = p3.run()
    assert [r.status for r in res] == ["ran", "ran"]
    assert [r.result["value"] for r in res] == [5, 6]
    assert calls == ["produce", "consume", "produce", "consume"]


def test_partial_run_force_and_errors(tmp_path):
    calls = []

    def a(cfg, wd):
        calls.append("a")
        return 1

    def b(cfg, wd):
        calls.append("b")
        if cfg.get("boom"):
            raise RuntimeError("bang")
        return 2

    stages = [Stage("a", a), Stage("b", b, depends_on=("a",))]
    p = Pipeline(stages, tmp_path, {"boom": False})
    p.run()
    assert p.run(only=["b"])[0].status == "cached"
    assert p.run(force=True, only=["a"])[0].status == "ran"

    bad = Pipeline(stages, tmp_path / "bad", {"boom": True})
    results = bad.run()
    assert results[0].status == "ran"
    assert results[1].status == "failed" and "RuntimeError: bang" in results[1].error
    manifest = (tmp_path / "bad" / ".toikhoi" / "manifest.json").read_text()
    assert '"status": "failed"' in manifest

    # A stage whose dependency never ran cannot be requested alone on a fresh workdir.
    with pytest.raises(ValueError):
        Pipeline(stages, tmp_path / "fresh", {}).run(only=["b"])
    with pytest.raises(ValueError):
        Pipeline([Stage("x", a, depends_on=("nope",))], tmp_path, {})
