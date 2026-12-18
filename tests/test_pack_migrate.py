"""Tests for legacy SampleRegistry JSON -> TK Pack v1 migration."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.packs import load_pack

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOIKHOI_KIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("TOIKHOI_KIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TOIKHOI_KIT_SHARE_DIR", str(tmp_path / "share"))


def _tone(path: Path, freq: float = 220.0, sr: int = 8000, seconds: float = 0.25) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    AudioBuffer((0.3 * np.sin(2 * np.pi * freq * t))[None, :], sr).save(path)
    return path


def _legacy_registry(tmp_path: Path) -> tuple[Path, Path, Path]:
    audio_dir = tmp_path / "legacy_audio"
    kick = _tone(audio_dir / "kick.wav", 80.0)
    bass = _tone(audio_dir / "bass.wav", 55.0)
    registry = tmp_path / "registry.json"
    records = [
        {
            "id": "keys_1",
            "source": "import",
            "path": str(kick),
            "instrument": "Electric Keys",
            "style": "Bedroom Pop",
            "bpm": 108.0,
            "bars": 4.0,
            "key": "C major",
            "sample_rate": 8000,
            "duration": 0.25,
            "tags": ["warm", "chords"],
            "mood": "bright",
            "custom_meta": {"seed": 7, "nested": ["a", "b"]},
            "verified": True,
            "qc_passed": True,
            "loopable": True,
            "analysis": {"peak_db": -10.5},
        },
        {
            "id": "bass_1",
            "source": "import",
            "path": str(bass),
            "instrument": "Synth Bass",
            "style": "Minimal Rnb",
            "bpm": 108.4,
            "key": "A minor",
            "tags": ["sub"],
            "provenance": {"type": "recorded", "provider": "legacy"},
            "extra_field": [1, 2, 3],
        },
        {
            "id": "missing_audio",
            "source": "import",
            "path": str(tmp_path / "does-not-exist.wav"),
            "instrument": "fx",
            "tags": [],
        },
    ]
    registry.write_text(json.dumps(records, indent=2), encoding="utf-8")
    return registry, audio_dir, kick


def test_migrate_dry_run_does_not_write(tmp_path: Path) -> None:
    registry, _audio_dir, _kick = _legacy_registry(tmp_path)
    output = tmp_path / "migrated-pack"
    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(registry),
            "--output",
            str(output),
            "--format",
            "yaml",
            "--dry-run",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stderr
    plan = json.loads(res.stdout)
    assert plan["dry_run"] is True
    assert plan["pack_id"] == "migrated/migrated-pack"
    assert plan["assets"] == 3
    assert plan["written"] == []
    assert {entry["path"] for entry in plan["files"]} == {
        "pack.toml",
        "collections/samples.yaml",
    }
    assert not output.exists()
    manifest_text = next(f["content"] for f in plan["files"] if f["path"] == "pack.toml")
    assert tomllib.loads(manifest_text)["pack"]["id"] == "migrated/migrated-pack"
    # Audio outside the output pack is documented in warnings and assets.root.
    assert any("outside the pack" in warning for warning in plan["warnings"])
    assert plan["assets_root"].startswith("..")
    # Original registry untouched.
    assert json.loads(registry.read_text(encoding="utf-8"))[0]["mood"] == "bright"


def test_migrate_write_preserves_metadata_and_output_is_valid_pack(tmp_path: Path) -> None:
    registry, _audio_dir, kick = _legacy_registry(tmp_path)
    output = tmp_path / "my-pack"
    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(registry),
            "--output",
            str(output),
            "--format",
            "yaml",
            "--pack-id",
            "local/legacy",
            "--name",
            "Legacy Pack",
            "--license",
            "CC-BY-4.0",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stderr
    result = json.loads(res.stdout)
    assert result["dry_run"] is False
    assert result["pack_id"] == "local/legacy"
    assert len(result["written"]) == 2
    assert (output / "pack.toml").is_file()
    assert (output / "collections/samples.yaml").is_file()

    manifest = tomllib.loads((output / "pack.toml").read_text(encoding="utf-8"))
    assert manifest["pack"]["id"] == "local/legacy"
    assert manifest["pack"]["name"] == "Legacy Pack"
    assert manifest["pack"]["license"] == "CC-BY-4.0"
    assert manifest["assets"]["root"] == result["assets_root"]

    collection = yaml.safe_load((output / "collections/samples.yaml").read_text(encoding="utf-8"))
    assert collection["schema_version"] == 1
    assets = {item["id"]: item for item in collection["assets"]}
    keys = assets["keys_1"]
    assert keys["music"]["bpm"] == 108.0
    assert keys["music"]["key"] == "C major"
    assert keys["music"]["bars"] == 4.0
    assert keys["audio"]["sample_rate"] == 8000
    assert keys["audio"]["duration"] == 0.25
    assert keys["mood"] == "bright"
    assert keys["style"] == "Bedroom Pop"
    assert keys["source"] == "import"
    assert keys["custom_meta"] == {"seed": 7, "nested": ["a", "b"]}
    assert keys["analysis"] == {"peak_db": -10.5}
    assert keys["verified"] is True and keys["qc_passed"] is True
    assert keys["loopable"] is True
    assert keys["quality"]["status"] == "verified"
    assert keys["quality"]["qc_passed"] is True
    bass = assets["bass_1"]
    assert bass["tags"] == ["sub"]
    assert bass["provenance"] == {"type": "recorded", "provider": "legacy"}
    assert bass["extra_field"] == [1, 2, 3]
    assert assets["missing_audio"]["path"].endswith("does-not-exist.wav")

    # Output pack loads, validates, registers, compiles and searches.
    loaded = load_pack(output)
    assert loaded.id == "local/legacy"
    assert len(loaded.assets) == 3
    migrated_kick = loaded.get_asset("keys_1")
    assert migrated_kick is not None
    assert migrated_kick.available is True
    assert migrated_kick.resolved_path == kick.resolve()

    res = runner.invoke(app, ["pack", "validate", str(output), "--json"])
    assert res.exit_code == 0, res.stderr
    assert json.loads(res.stdout)["warnings"]

    res = runner.invoke(app, ["pack", "add", str(output), "--json"])
    assert res.exit_code == 0, res.stderr
    res = runner.invoke(app, ["pack", "build", "--all", "--json"])
    assert res.exit_code == 0, res.stderr
    assert json.loads(res.stdout)["built"] == ["local/legacy"]

    res = runner.invoke(app, ["sample", "search", "--pack-id", "local/legacy", "--json"])
    assert res.exit_code == 0, res.stderr
    search = json.loads(res.stdout)
    assert search["total"] == 3
    hit = next(item for item in search["results"] if item["uid"] == "local/legacy:keys_1")
    assert hit["metadata"]["mood"] == "bright"
    assert hit["metadata"]["custom_meta"]["seed"] == 7
    assert hit["source_file"] == "collections/samples.yaml"

    res = runner.invoke(app, ["sample", "path", "local/legacy:keys_1", "--json"])
    assert res.exit_code == 0, res.stderr
    assert Path(json.loads(res.stdout)["path"]) == kick.resolve()
    assert hashlib.sha256(kick.read_bytes()).hexdigest()


def test_migrate_error_cases(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(missing),
            "--output",
            str(tmp_path / "out"),
            "--dry-run",
            "--json",
        ],
    )
    assert res.exit_code == 4
    assert json.loads(res.stderr)["error"]["code"] == "not_found"

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(bad),
            "--output",
            str(tmp_path / "out"),
            "--dry-run",
            "--json",
        ],
    )
    assert res.exit_code == 3
    err = json.loads(res.stderr)["error"]
    assert err["code"] == "validation_error"
    assert "invalid legacy registry JSON" in err["message"]

    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(bad),
            "--output",
            str(tmp_path / "out"),
            "--format",
            "toml",
            "--dry-run",
            "--json",
        ],
    )
    assert res.exit_code == 2
    assert json.loads(res.stderr)["error"]["code"] == "usage_error"

    # Refuses overwriting existing migration targets unless --force.
    registry, _audio_dir, _kick = _legacy_registry(tmp_path)
    output = tmp_path / "existing"
    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(registry),
            "--output",
            str(output),
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stderr
    res = runner.invoke(
        app,
        [
            "pack",
            "migrate",
            "--from",
            str(registry),
            "--output",
            str(output),
            "--json",
        ],
    )
    assert res.exit_code == 3
    assert json.loads(res.stderr)["error"]["code"] == "conflict"
