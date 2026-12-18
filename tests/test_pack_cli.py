"""CLI tests for TK Pack v1 commands (pack, catalog, sample extensions, schema)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.packs import Catalog, PackRegistry, SearchQuery

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOIKHOI_KIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("TOIKHOI_KIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TOIKHOI_KIT_SHARE_DIR", str(tmp_path / "share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))


def _tone(path: Path, sr: int = 8000, seconds: float = 0.25) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    AudioBuffer((0.3 * np.sin(2 * np.pi * 220 * t))[None, :], sr).save(path)
    return path


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


MANIFEST = """\
schema_version = 1

[pack]
id = "acme/demo"
name = "Demo Pack"
version = "1.0.0"
description = "CLI test pack"
authors = ["Test Author"]
license = "CC0-1.0"
visibility = "public"
keywords = ["test"]

[compatibility]
kit = ">=0.1"

[collections]
include = ["collections/**/*.yaml"]

[assets]
root = "assets"

[build]
strict = true
verify_hashes = false
"""


def make_pack(root: Path, *, pack_id: str = "acme/demo", with_audio: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    manifest = MANIFEST.replace('id = "acme/demo"', f'id = "{pack_id}"')
    _write(root / "pack.toml", manifest)
    kick_bytes = b""
    if with_audio:
        kick = _tone(root / "assets/drums/kick-01.wav")
        loop = _tone(root / "assets/melodic/loop-01.wav", seconds=0.2)
        kick_bytes = kick.read_bytes()
        kick_sha = hashlib.sha256(kick_bytes).hexdigest()
        loop_sha = hashlib.sha256(loop.read_bytes()).hexdigest()
    else:
        kick_sha = "0" * 64
        loop_sha = "0" * 64
    collection_drums = {
        "schema_version": 1,
        "collection": {"id": "drums.kicks", "name": "Kicks"},
        "assets": [
            {
                "id": "kick-01",
                "name": "Soft Kick 01",
                "path": "drums/kick-01.wav",
                "kind": "one-shot",
                "instrument": "drums.kick",
                "category": "drums",
                "description": "Soft warm kick",
                "tags": ["kick", "soft"],
                "music": {"bpm": 90, "key": "C major", "chord": "C", "bars": 1},
                "audio": {
                    "sample_rate": 8000,
                    "channels": 1,
                    "duration": 0.25,
                    "sha256": kick_sha,
                },
                "quality": {"status": "verified", "qc_passed": True},
                "mood": "warm",
                "custom_extra": {"nested": True},
            },
            {
                "id": "ghost-01",
                "name": "Ghost FX",
                "path": "drums/ghost-01.wav",
                "kind": "fx",
                "instrument": "fx",
                "category": "fx",
                "tags": ["ghost"],
                "quality": {"status": "unknown"},
            },
        ],
    }
    collection_loops = {
        "schema_version": 1,
        "collection": {"id": "melodic.loops", "name": "Loops"},
        "assets": [
            {
                "id": "loop-01",
                "name": "Ambient Loop 01",
                "path": "melodic/loop-01.wav",
                "kind": "loop",
                "instrument": "guitar",
                "category": "loops",
                "description": "Ambient guitar loop",
                "tags": ["guitar", "ambient"],
                "music": {"bpm": 90, "key": "C major", "chord": "Cmaj7", "bars": 2},
                "audio": {
                    "sample_rate": 8000,
                    "channels": 1,
                    "duration": 0.2,
                    "sha256": loop_sha,
                },
                "loop": {"enabled": True},
                "quality": {"status": "processed", "qc_passed": True},
            }
        ],
    }
    _write(
        root / "collections/drums.yaml",
        yaml.safe_dump(collection_drums, sort_keys=False),
    )
    _write(
        root / "collections/loops.yaml",
        yaml.safe_dump(collection_loops, sort_keys=False),
    )
    return root


def _add_and_build(pack_root: Path, pack_id: str = "acme/demo") -> None:
    res = runner.invoke(app, ["pack", "add", str(pack_root), "--json"])
    assert res.exit_code == 0, res.stderr
    res = runner.invoke(app, ["pack", "build", "--all", "--json"])
    assert res.exit_code == 0, res.stderr


def _json(result) -> Any:
    return json.loads(result.stdout)


def _err(result) -> dict[str, Any]:
    return json.loads(result.stderr)


# ---- pack lifecycle and catalog -------------------------------------------


def test_pack_init_validate_add_list_info_path_remove(tmp_path: Path) -> None:
    target = tmp_path / "new-pack"
    res = runner.invoke(app, ["pack", "init", str(target), "--json"])
    assert res.exit_code == 0, res.stderr
    data = _json(res)
    assert data["ok"] is True
    assert (target / "pack.toml").is_file()
    assert (target / "collections/assets.yaml").is_file()
    assert (target / "assets").is_dir()
    pack_id = data["pack_id"]

    # Refuses non-empty directory without --force.
    res = runner.invoke(app, ["pack", "init", str(target), "--json"])
    assert res.exit_code == 3
    assert _err(res)["error"]["code"] == "validation_error"
    res = runner.invoke(app, ["pack", "init", str(target), "--force", "--json"])
    assert res.exit_code == 0

    res = runner.invoke(app, ["pack", "validate", str(target), "--json"])
    assert res.exit_code == 0
    assert _json(res)["ok"] is True

    res = runner.invoke(app, ["pack", "add", str(target), "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["id"] == pack_id

    # Validate by registered id.
    res = runner.invoke(app, ["pack", "validate", pack_id, "--json"])
    assert res.exit_code == 0
    assert _json(res)["pack_id"] == pack_id

    res = runner.invoke(app, ["pack", "list", "--json"])
    assert res.exit_code == 0
    listed = _json(res)
    assert isinstance(listed, list) and listed[0]["id"] == pack_id
    assert listed[0]["status"] == "ok"

    res = runner.invoke(app, ["pack", "info", pack_id, "--json"])
    assert res.exit_code == 0
    info = _json(res)
    assert info["id"] == pack_id
    assert info["collections"][0]["id"] == "starters.assets"
    assert info["counts"]["assets"] == 0

    res = runner.invoke(app, ["pack", "path", pack_id, "--json"])
    assert res.exit_code == 0
    assert Path(_json(res)["path"]) == target.resolve()

    res = runner.invoke(app, ["pack", "disable", pack_id, "--json"])
    assert res.exit_code == 0 and _json(res)["enabled"] is False
    res = runner.invoke(app, ["pack", "enable", pack_id, "--json"])
    assert res.exit_code == 0 and _json(res)["enabled"] is True

    res = runner.invoke(app, ["pack", "remove", pack_id, "--json"])
    assert res.exit_code == 0
    assert _json(res)["removed"] == pack_id
    res = runner.invoke(app, ["pack", "list", "--json"])
    assert res.exit_code == 0 and _json(res) == []


def test_pack_build_search_and_catalog_commands(tmp_path: Path) -> None:
    pack_root = make_pack(tmp_path / "pack")
    _add_and_build(pack_root)

    res = runner.invoke(app, ["pack", "build", "--json"])
    assert res.exit_code == 0
    data = _json(res)
    assert data["catalog_generation"] == 2
    assert data["skipped"] == ["acme/demo"]

    res = runner.invoke(app, ["pack", "build", "--all", "--force", "--json"])
    assert res.exit_code == 0
    assert _json(res)["built"] == ["acme/demo"]

    res = runner.invoke(app, ["pack", "status", "--json"])
    assert res.exit_code == 0
    status = _json(res)
    assert status["catalog_generation"] == 3
    assert status["stale"] is False
    assert status["packs"][0]["id"] == "acme/demo"
    assert status["missing_audio"] == {"acme/demo": ["acme/demo:ghost-01"]}

    res = runner.invoke(app, ["catalog", "info", "--json"])
    assert res.exit_code == 0
    assert _json(res)["catalog_generation"] == 3
    assert _json(res)["assets"] == 3

    res = runner.invoke(app, ["catalog", "stats", "--json"])
    assert res.exit_code == 0
    stats = _json(res)
    assert stats["assets"] == 3
    assert stats["by_pack"]["acme/demo"] == 3
    assert stats["by_kind"]["loop"] == 1
    assert stats["availability"] == {"available": 2, "missing": 1}

    res = runner.invoke(app, ["catalog", "path"])
    assert res.exit_code == 0
    assert _json(res)["path"].endswith("catalog.sqlite")

    res = runner.invoke(app, ["catalog", "verify", "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["ok"] is True

    res = runner.invoke(app, ["catalog", "rebuild", "--json"])
    assert res.exit_code == 0
    assert _json(res)["catalog_generation"] == 4
    assert _json(res)["built"] == ["acme/demo"]

    res = runner.invoke(app, ["catalog", "doctor", "--json"])
    assert res.exit_code == 0
    assert _json(res)["ok"] is True

    res = runner.invoke(app, ["pack", "doctor", "--json"])
    assert res.exit_code == 0
    assert _json(res)["ok"] is True
    warnings = _json(res)["warnings"]
    assert any(w.get("code") == "PACK_MISSING_FILE" for w in warnings)

    res = runner.invoke(app, ["pack", "sync", "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["synced"] == ["acme/demo"]

    res = runner.invoke(app, ["catalog", "clean", "--json"])
    assert res.exit_code == 0
    assert _json(res)["removed"]
    assert not (tmp_path / "cache/catalog.sqlite").exists()
    # Metadata and audio are untouched by clean.
    assert (pack_root / "pack.toml").is_file()
    assert (pack_root / "assets/drums/kick-01.wav").is_file()
    assert (pack_root / "collections/drums.yaml").is_file()


def test_sample_search_envelope_filters_and_legacy_registry(tmp_path: Path) -> None:
    pack_root = make_pack(tmp_path / "pack")
    _add_and_build(pack_root)

    res = runner.invoke(app, ["sample", "search", "--json"])
    assert res.exit_code == 0, res.stderr
    data = _json(res)
    assert data["schema_version"] == 1 and data["ok"] is True
    assert data["catalog_generation"] >= 1
    assert data["total"] == 3 and data["limit"] == 20 and data["offset"] == 0
    by_uid = {hit["uid"]: hit for hit in data["results"]}
    kick = by_uid["acme/demo:kick-01"]
    assert kick["id"] == "acme/demo:kick-01"
    assert kick["metadata"]["custom_extra"] == {"nested": True}
    assert kick["metadata"]["mood"] == "warm"
    assert kick["source_file"] == "collections/drums.yaml"
    assert kick["source_pointer"] == "/assets/0"
    assert kick["source_line"] is not None
    assert kick["available"] is True
    assert Path(kick["path"]).is_file()
    assert isinstance(kick["match_reasons"], list)

    # Piped stdout (no --json) is JSON automatically.
    piped = runner.invoke(app, ["sample", "search", "kick"])
    assert piped.exit_code == 0
    piped_data = json.loads(piped.stdout)
    assert piped_data["total"] == 1
    assert "tag:kick" in piped_data["results"][0]["match_reasons"]

    res = runner.invoke(
        app,
        [
            "sample",
            "search",
            "--instrument",
            "drums.kick",
            "--tag",
            "kick",
            "--tag",
            "soft",
            "--category",
            "drums",
            "--chord",
            "C",
            "--verified",
            "--qc-passed",
            "--bpm",
            "92",
            "--bpm-tolerance",
            "2",
            "--key",
            "C major",
            "--kind",
            "one-shot",
            "--pack-id",
            "acme/demo",
            "--collection",
            "drums.kicks",
            "--limit",
            "5",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stderr
    filtered = _json(res)
    assert filtered["total"] == 1
    assert filtered["results"][0]["uid"] == "acme/demo:kick-01"
    assert filtered["limit"] == 5 and filtered["offset"] == 0

    res = runner.invoke(app, ["sample", "search", "--loopable", "--json"])
    assert res.exit_code == 0
    assert [h["uid"] for h in _json(res)["results"]] == ["acme/demo:loop-01"]

    res = runner.invoke(app, ["sample", "search", "--no-verified", "--json"])
    assert res.exit_code == 0
    assert {h["uid"] for h in _json(res)["results"]} == {
        "acme/demo:ghost-01",
        "acme/demo:loop-01",
    }

    res = runner.invoke(app, ["sample", "search", "--available", "--json"])
    assert res.exit_code == 0
    assert _json(res)["total"] == 2

    res = runner.invoke(app, ["sample", "search", "--limit", "1", "--offset", "1", "--json"])
    assert res.exit_code == 0
    page = _json(res)
    assert page["total"] == 3 and page["limit"] == 1 and page["offset"] == 1
    assert len(page["results"]) == 1
    again = runner.invoke(app, ["sample", "search", "--limit", "1", "--offset", "1", "--json"])
    assert _json(again)["results"] == page["results"]

    res = runner.invoke(app, ["sample", "search", "--text", "definitely-no-match", "--json"])
    assert res.exit_code == 0
    assert _json(res)["total"] == 0 and _json(res)["results"] == []

    # Direct pack search does not require registration and returns the envelope.
    res = runner.invoke(app, ["sample", "search", "--pack", str(pack_root), "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["total"] == 3

    # list is a bounded search alias.
    res = runner.invoke(app, ["sample", "list", "--kind", "loop", "--json"])
    assert res.exit_code == 0
    assert _json(res)["total"] == 1

    # Legacy registry mode still returns a compatible list.
    legacy_registry = tmp_path / "registry.json"
    res = runner.invoke(
        app,
        [
            "sample",
            "ingest",
            str(pack_root / "assets/drums/kick-01.wav"),
            "--registry",
            str(legacy_registry),
            "--instrument",
            "drums",
            "--style",
            "test",
            "--tag",
            "short",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stderr
    res = runner.invoke(
        app,
        ["sample", "search", "--registry", str(legacy_registry), "--tag", "short", "--json"],
    )
    assert res.exit_code == 0
    legacy = _json(res)
    assert isinstance(legacy, list) and legacy[0]["instrument"] == "drums"
    assert legacy[0]["style"] == "test"


def test_sample_info_source_path_fetch_export_verify_analyze_qc_recommend(
    tmp_path: Path,
) -> None:
    pack_root = make_pack(tmp_path / "pack")
    _add_and_build(pack_root)
    uid = "acme/demo:kick-01"
    ghost = "acme/demo:ghost-01"

    res = runner.invoke(app, ["sample", "info", uid, "--json"])
    assert res.exit_code == 0, res.stderr
    info = _json(res)
    assert info["uid"] == uid and info["pack"]["id"] == "acme/demo"
    assert info["metadata"]["custom_extra"] == {"nested": True}

    res = runner.invoke(app, ["sample", "info", "acme/demo:nope", "--json"])
    assert res.exit_code == 4
    assert _err(res)["error"]["code"] == "not_found"

    res = runner.invoke(app, ["sample", "source", uid, "--json"])
    assert res.exit_code == 0
    source = _json(res)
    assert source["source_file"] == "collections/drums.yaml"
    assert source["source_pointer"] == "/assets/0"
    assert source["source_line"] and source["source_line"] > 0
    assert Path(source["source_root"]) == pack_root.resolve()
    assert Path(source["source_path"]).is_file()
    assert Path(source["asset_path"]).is_file()

    res = runner.invoke(app, ["sample", "path", uid, "--json"])
    assert res.exit_code == 0
    path = Path(_json(res)["path"])
    assert path == (pack_root / "assets/drums/kick-01.wav").resolve()

    res = runner.invoke(app, ["sample", "path", ghost, "--json"])
    assert res.exit_code == 4
    assert _err(res)["error"]["code"] == "not_found"

    out_dir = tmp_path / "fetched"
    res = runner.invoke(app, ["sample", "fetch", uid, "--out", str(out_dir), "--json"])
    assert res.exit_code == 0, res.stderr
    dest = Path(_json(res)["out"])
    assert dest.read_bytes() == (pack_root / "assets/drums/kick-01.wav").read_bytes()

    res = runner.invoke(app, ["sample", "fetch", ghost, "--out", str(out_dir), "--json"])
    assert res.exit_code == 4
    assert _err(res)["error"]["code"] == "not_found"

    export_path = tmp_path / "export" / "kick.json"
    res = runner.invoke(app, ["sample", "export", uid, "--output", str(export_path), "--json"])
    assert res.exit_code == 0, res.stderr
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported["uid"] == uid
    assert exported["metadata"]["custom_extra"] == {"nested": True}
    assert _json(res)["out"] == str(export_path)

    res = runner.invoke(app, ["sample", "verify", uid, "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["ok"] is True
    assert _json(res)["actual_sha256"] == _json(res)["expected_sha256"]

    res = runner.invoke(app, ["sample", "verify", ghost, "--json"])
    assert res.exit_code == 7
    assert _json(res)["ok"] is False
    assert _err(res)["error"]["code"] == "integrity_error"

    res = runner.invoke(app, ["sample", "analyze", uid, "--json"])
    assert res.exit_code == 0, res.stderr
    analysis = _json(res)
    assert {"duration", "sample_rate", "bpm", "key"} <= set(analysis)
    # File-based analyze remains supported.
    res = runner.invoke(
        app,
        ["sample", "analyze", str(pack_root / "assets/drums/kick-01.wav"), "--json"],
    )
    assert res.exit_code == 0
    assert _json(res)["sample_rate"] == 8000

    res = runner.invoke(app, ["sample", "qc", uid, "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["ok"] is True

    res = runner.invoke(app, ["sample", "qc", ghost, "--json"])
    assert res.exit_code == 1
    assert _json(res)["ok"] is False
    assert _err(res)["error"]["code"] == "qc_failed"

    res = runner.invoke(
        app,
        ["sample", "recommend", "--bpm", "90", "--key", "C major", "--limit", "5", "--json"],
    )
    assert res.exit_code == 0, res.stderr
    rec = _json(res)
    assert rec["ok"] is True and rec["recommendations_only"] is True
    assert rec["results"]
    assert any("bpm:exact" in hit["match_reasons"] for hit in rec["results"])
    res = runner.invoke(app, ["sample", "recommend", uid, "--bpm", "180", "--limit", "5", "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["results"]
    assert all(hit["uid"] != uid for hit in _json(res)["results"])


def test_pack_scan_and_index_require_explicit_write(tmp_path: Path) -> None:
    root = make_pack(tmp_path / "scan-pack")
    collection_path = root / "collections/drums.yaml"
    original = collection_path.read_text(encoding="utf-8")
    # Add an undeclared audio file.
    extra = _tone(root / "assets/extra/tom-01.wav")
    before = collection_path.stat().st_mtime_ns

    res = runner.invoke(app, ["pack", "scan", str(root), "--json"])
    assert res.exit_code == 0, res.stderr
    scan = _json(res)
    assert scan["declared"] == 3 and scan["found"] == 3
    assert "extra/tom-01.wav" in scan["undeclared"]

    res = runner.invoke(app, ["pack", "index", str(root), "--json"])
    assert res.exit_code == 0, res.stderr
    plan = _json(res)
    assert plan["dry_run"] is True and plan["write"] is False
    assert plan["written"] == []
    assert plan["new_assets"]
    assert plan["updates"]
    assert collection_path.read_text(encoding="utf-8") == original
    assert collection_path.stat().st_mtime_ns == before
    assert not (root / "collections/indexed.yaml").exists()

    res = runner.invoke(app, ["pack", "index", str(root), "--write", "--json"])
    assert res.exit_code == 0, res.stderr
    written = _json(res)
    assert written["write"] is True and written["written"]
    loaded_text = collection_path.read_text(encoding="utf-8")
    assert loaded_text != original
    doc = yaml.safe_load(loaded_text)
    kick = next(a for a in doc["assets"] if a["id"] == "kick-01")
    assert (
        kick["audio"]["sha256"]
        == hashlib.sha256((root / "assets/drums/kick-01.wav").read_bytes()).hexdigest()
    )
    assert (root / "collections/indexed.yaml").is_file()
    assert extra.is_file()

    res = runner.invoke(app, ["pack", "validate", str(root), "--json"])
    assert res.exit_code == 0, res.stderr


def test_schema_commands(tmp_path: Path) -> None:
    res = runner.invoke(app, ["schema", "list", "--json"])
    assert res.exit_code == 0
    names = {item["name"] for item in _json(res)}
    assert {"pack", "collection", "sample"} <= names

    res = runner.invoke(app, ["schema", "show", "asset"])
    assert res.exit_code == 0
    shown = json.loads(res.stdout)
    assert shown["title"].startswith("TK Pack Sample")

    res = runner.invoke(app, ["schema", "export", "pack", "--format", "json"])
    assert res.exit_code == 0
    exported = json.loads(res.stdout)
    assert exported["title"].startswith("TK Pack Manifest")

    out = tmp_path / "pack.schema.json"
    res = runner.invoke(
        app, ["schema", "export", "pack", "--format", "json", "--out", str(out), "--json"]
    )
    assert res.exit_code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["title"].startswith("TK Pack Manifest")
    assert Path(_json(res)["out"]) == out

    pack_root = make_pack(tmp_path / "schema-pack")
    res = runner.invoke(app, ["schema", "validate", str(pack_root / "pack.toml"), "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["schema"] == "pack"

    res = runner.invoke(
        app, ["schema", "validate", str(pack_root / "collections/drums.yaml"), "--json"]
    )
    assert res.exit_code == 0, res.stderr
    assert _json(res)["schema"] == "collection"

    asset_doc = tmp_path / "asset.yaml"
    asset_doc.write_text("id: a1\nname: A1\npath: a1.wav\nkind: one-shot\n", encoding="utf-8")
    res = runner.invoke(app, ["schema", "validate", str(asset_doc), "--json"])
    assert res.exit_code == 0, res.stderr
    assert _json(res)["schema"] == "sample"

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    res = runner.invoke(app, ["schema", "validate", str(bad_json), "--json"])
    assert res.exit_code == 3
    err = _err(res)["error"]
    assert err["code"] == "validation_error"
    assert "invalid JSON" in err["message"] and "line" in err["message"]

    future = tmp_path / "future.yaml"
    future.write_text(
        "schema_version: 2\npack: {}\ncollections: {include: [x]}\n", encoding="utf-8"
    )
    res = runner.invoke(app, ["schema", "validate", str(future), "--json"])
    assert res.exit_code == 8
    assert _err(res)["error"]["code"] == "incompatible_schema"

    invalid_asset = tmp_path / "invalid-asset.json"
    invalid_asset.write_text(
        json.dumps({"id": "bad:id", "name": "Bad", "path": "../x.wav", "kind": "nope"}),
        encoding="utf-8",
    )
    res = runner.invoke(app, ["schema", "validate", str(invalid_asset), "--json"])
    assert res.exit_code == 3
    assert _err(res)["error"]["code"] == "validation_error"


def test_structured_errors_conflict_stale_compile_and_redaction(tmp_path: Path) -> None:
    pack_root = make_pack(tmp_path / "demo")
    other_root = make_pack(tmp_path / "other")

    # Missing pack.
    res = runner.invoke(app, ["pack", "info", "nope/missing", "--json"])
    assert res.exit_code == 4
    envelope = _err(res)
    assert envelope["schema_version"] == 1 and envelope["ok"] is False
    assert envelope["error"]["code"] == "not_found"

    # Invalid manifest / unsupported schema / path traversal.
    bad = tmp_path / "bad-pack"
    make_pack(bad)
    (bad / "pack.toml").write_text(
        MANIFEST.replace('license = "CC0-1.0"', "bogus = 1"), encoding="utf-8"
    )
    res = runner.invoke(app, ["pack", "validate", str(bad), "--json"])
    assert res.exit_code == 3
    assert _err(res)["error"]["code"] == "validation_error"

    future = tmp_path / "future-pack"
    make_pack(future)
    (future / "pack.toml").write_text(
        MANIFEST.replace("schema_version = 1", "schema_version = 2"), encoding="utf-8"
    )
    res = runner.invoke(app, ["pack", "validate", str(future), "--json"])
    assert res.exit_code == 8
    assert _err(res)["error"]["code"] == "incompatible_schema"

    traversal = tmp_path / "traversal-pack"
    make_pack(traversal)
    coll = yaml.safe_load((traversal / "collections/drums.yaml").read_text())
    coll["assets"][0]["path"] = "../escape.wav"
    (traversal / "collections/drums.yaml").write_text(yaml.safe_dump(coll))
    res = runner.invoke(app, ["pack", "validate", str(traversal), "--json"])
    assert res.exit_code == 3
    assert _err(res)["error"]["code"] == "validation_error"

    # Conflict: same pack id from a different source.
    res = runner.invoke(app, ["pack", "add", str(pack_root), "--json"])
    assert res.exit_code == 0
    res = runner.invoke(app, ["pack", "add", str(other_root), "--json"])
    assert res.exit_code == 3
    assert _err(res)["error"]["code"] == "conflict"

    # Credentialed URL is refused without leaking the secret.
    res = runner.invoke(
        app,
        [
            "pack",
            "add",
            "https://user:super-secret@example.com/pack.zip",
            "--source-type",
            "http",
            "--json",
        ],
    )
    assert res.exit_code == 5
    assert "super-secret" not in res.stderr
    assert _err(res)["error"]["code"] == "auth_error"

    # Usage error envelope.
    res = runner.invoke(
        app,
        [
            "sample",
            "search",
            "--registry",
            str(tmp_path / "r.json"),
            "--pack",
            str(pack_root),
            "--json",
        ],
    )
    assert res.exit_code == 2
    assert _err(res)["error"]["code"] == "usage_error"

    # Build valid catalog, then break a collection: compile fails and old catalog stays readable.
    res = runner.invoke(app, ["pack", "build", "--all", "--json"])
    assert res.exit_code == 0
    old_gen = _json(res)["catalog_generation"]
    peek = Catalog(Path(str(tmp_path / "cache")), freshness="manual").search(SearchQuery(limit=10))
    assert peek.total == 3
    # Switch configured freshness to manual so reads do not auto-rebuild.
    PackRegistry().set_freshness("manual")
    (pack_root / "collections/drums.yaml").write_text("schema_version: 9\n", encoding="utf-8")
    res = runner.invoke(app, ["pack", "build", "--all", "--force", "--json"])
    assert res.exit_code == 6
    assert _err(res)["error"]["code"] == "compile_failed"
    res = runner.invoke(app, ["sample", "search", "--json"])
    assert res.exit_code == 0
    assert _json(res)["total"] == 3
    assert _json(res)["catalog_generation"] == old_gen

    # Strict freshness reports stale_catalog with exit 9.
    PackRegistry().set_freshness("strict")
    res = runner.invoke(app, ["sample", "search", "--json"])
    assert res.exit_code == 9
    assert _err(res)["error"]["code"] == "stale_catalog"
    res = runner.invoke(app, ["catalog", "info", "--json"])
    assert res.exit_code == 9
    assert _err(res)["error"]["code"] == "stale_catalog"


def test_human_output_on_tty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pack_root = make_pack(tmp_path / "pack")
    _add_and_build(pack_root)
    monkeypatch.setattr("toikhoi_kit.cli._stdout_is_tty", lambda: True)
    res = runner.invoke(app, ["pack", "list"])
    assert res.exit_code == 0
    assert "acme/demo" in res.stdout
    res = runner.invoke(app, ["sample", "search", "--text", "kick"])
    assert res.exit_code == 0
    assert "acme/demo:kick-01" in res.stdout
    res = runner.invoke(app, ["sample", "path", "acme/demo:kick-01"])
    assert res.exit_code == 0
    assert res.stdout.strip() == str((pack_root / "assets/drums/kick-01.wav").resolve())
