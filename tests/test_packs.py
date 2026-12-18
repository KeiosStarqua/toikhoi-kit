"""Tests for TK Pack System loader, registry, compiler and catalog."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
import yaml

from toikhoi_kit.packs import (
    AssetResolver,
    Catalog,
    PackCompiler,
    PackConflictError,
    PackNotFoundError,
    PackRegistry,
    PackValidationError,
    PackValidator,
    StaleCatalogError,
    load_pack,
    pack_fingerprint,
    scan_source_files,
)
from toikhoi_kit.packs import db as pack_db


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOIKHOI_KIT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("TOIKHOI_KIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TOIKHOI_KIT_SHARE_DIR", str(tmp_path / "share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))


DEFAULT_MANIFEST = """\
schema_version = 1

[pack]
id = "acme/demo"
name = "Demo Pack"
version = "1.0.0"
description = "Synthetic test pack"
authors = ["Test Author"]
license = "CC0-1.0"
visibility = "public"
keywords = ["test", "synthetic"]

[compatibility]
kit = ">=0.1"

[collections]
include = ["collections/**/*.yaml", "collections/**/*.yml", "collections/**/*.toml"]
exclude = ["collections/**/_*.yaml"]

[assets]
root = "assets"

[build]
strict = true
verify_hashes = false
"""


def make_pack(
    root: Path,
    *,
    manifest_text: str = DEFAULT_MANIFEST,
    manifest_name: str = "pack.toml",
    collection_name: str = "collections/drums.yaml",
    collection: dict | None = None,
    files: dict[str, bytes] | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _write(root / manifest_name, manifest_text)
    if collection is not None:
        if collection_name.endswith(".toml"):
            lines = [
                "schema_version = 1",
                f'[collection]\nid = "{collection["collection"]["id"]}"',
                "[defaults]" if collection.get("defaults") else "",
            ]
            # JSON strings for values keep TOML valid for simple test data.
            for key, value in (collection.get("defaults") or {}).items():
                if isinstance(value, dict):
                    lines.append(f"[defaults.{key}]")
                    for sub_key, sub_value in value.items():
                        lines.append(f"{sub_key} = {json.dumps(sub_value)}")
                else:
                    lines.append(f"{key} = {json.dumps(value)}")
            for asset in collection.get("assets", []):
                lines.append("[[assets]]")
                for key, value in asset.items():
                    if isinstance(value, (dict, list)):
                        lines.append(f"{key} = {json.dumps(value)}")
                    else:
                        lines.append(f"{key} = {json.dumps(value)}")
            _write(root / collection_name, "\n".join(lines) + "\n")
        else:
            _write(
                root / collection_name,
                yaml.safe_dump(collection, sort_keys=False),
            )
    for rel, content in (files or {}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    return root


def basic_collection() -> dict:
    return {
        "schema_version": 1,
        "collection": {
            "id": "drums.kicks",
            "name": "Drums",
            "description": "Kicks",
        },
        "defaults": {
            "kind": "one-shot",
            "tags": ["synthetic"],
            "category": "drums",
            "quality": {"status": "unknown", "qc_passed": False, "score": 0.5},
            "rights": {"license": "CC0-1.0", "redistribution": "allowed"},
            "music": {"bpm": 90},
            "reuse_notes": "default note",
        },
        "assets": [
            {
                "id": "kick-01",
                "name": "Kick 01",
                "path": "drums/kick-01.wav",
                "instrument": "drums.kick",
                "tags": ["kick", "soft"],
                "music": {"bpm": 90, "key": "Db major", "chord": "Db", "bars": 1},
                "audio": {"format": "wav", "sample_rate": 48000, "channels": 1, "duration": 0.5},
                "quality": {"status": "raw"},
                "reuse_notes": None,
                "legacy_field": {"nested": True},
                "provenance": {"type": "synthetic", "provider": "tests"},
            },
            {
                "id": "snare-01",
                "name": "Snare 01",
                "path": "drums/snare-01.wav",
                "instrument": "drums.snare",
                "tags": ["snare"],
                "music": {"key": "C# major", "chord": "C#maj7", "bars": 2},
                "audio": {"sample_rate": 44100, "channels": 2, "duration": 0.4},
                "loop": {"enabled": True},
                "quality": {"status": "verified", "qc_passed": True},
            },
        ],
    }


# ---- loader / validator -------------------------------------------------


def test_load_toml_manifest_yaml_collection_defaults_and_metadata(tmp_path: Path) -> None:
    kick_bytes = b"kick audio bytes"
    snare_bytes = b"snare audio bytes"
    root = make_pack(
        tmp_path / "pack",
        collection=basic_collection(),
        files={
            "assets/drums/kick-01.wav": kick_bytes,
            "assets/drums/snare-01.wav": snare_bytes,
        },
    )
    result = PackValidator().validate(root)
    assert result.ok
    assert result.errors == []
    assert not result.warnings
    pack = load_pack(root)
    assert pack.id == "acme/demo"
    assert pack.name == "Demo Pack"
    assert pack.version == "1.0.0"
    assert pack.manifest.pack.visibility == "public"
    assert pack.manifest.compatibility and pack.manifest.compatibility.kit == ">=0.1"
    assert len(pack.collections) == 1
    assert len(pack.assets) == 2
    kick = pack.get_asset("kick-01")
    assert kick is not None
    # defaults merged recursively, arrays replaced, explicit null clears inherited value
    assert kick.asset.tags == ["kick", "soft"]
    assert kick.asset.category == "drums"
    assert kick.asset.quality is not None
    assert kick.asset.quality.status == "raw"
    assert kick.asset.quality.qc_passed is False
    assert kick.asset.quality.score == 0.5
    assert kick.asset.rights is not None
    assert kick.asset.rights.license == "CC0-1.0"
    assert kick.asset.reuse_notes is None
    assert kick.asset.music is not None
    assert kick.asset.music.bpm == 90
    assert kick.asset.music.bars == 1
    assert kick.asset.music.key == "Db major"
    assert kick.asset.music.chord == "Db"
    assert kick.asset.audio is not None
    assert kick.asset.audio.duration == 0.5
    # source mapping and paths/hashes
    assert kick.source_file == "collections/drums.yaml"
    assert kick.source_pointer == "/assets/0"
    assert kick.source_line is not None and kick.source_line > 0
    assert kick.resolved_path == (root / "assets/drums/kick-01.wav").resolve()
    assert kick.available is True
    assert kick.sha256 == hashlib.sha256(kick_bytes).hexdigest()
    assert kick.uid == "acme/demo:kick-01"
    assert kick.pitch_class == 1
    assert kick.musical_mode == "major"
    # extra/legacy metadata preserved
    assert kick.metadata["legacy_field"] == {"nested": True}
    assert kick.metadata["provenance"]["type"] == "synthetic"
    assert kick.metadata["provenance"]["provider"] == "tests"
    assert kick.metadata["audio"]["sample_rate"] == 48000
    snare = pack.get_asset("snare-01")
    assert snare is not None
    assert snare.source_pointer == "/assets/1"
    assert snare.available is True
    assert snare.pitch_class == 1
    assert snare.musical_mode == "major"
    assert pack.asset_path("kick-01") == kick.resolved_path
    assert pack_fingerprint(root) == scan_source_files(root).fingerprint


def test_load_yaml_manifest_toml_collection(tmp_path: Path) -> None:
    manifest = yaml.safe_dump(
        {
            "schema_version": 1,
            "pack": {
                "id": "acme/yaml-pack",
                "name": "YAML Pack",
                "version": "0.1.0",
                "license": "MIT",
            },
            "collections": {"include": ["collections/**/*.toml"]},
            "assets": {"root": "assets"},
        },
        sort_keys=False,
    )
    root = make_pack(
        tmp_path / "pack",
        manifest_text=manifest,
        manifest_name="pack.yaml",
        files={"assets/guitar.wav": b"guitar"},
    )
    _write(
        root / "collections/loops.toml",
        """\
schema_version = 1

[collection]
id = "loops.guitar"

[defaults]
kind = "loop"
tags = ["loop"]

[[assets]]
id = "guitar-01"
name = "Guitar 01"
path = "guitar.wav"

[assets.music]
bpm = 72
key = "C major"
""",
    )
    pack = load_pack(root)
    assert pack.id == "acme/yaml-pack"
    asset = pack.get_asset("guitar-01")
    assert asset is not None
    assert asset.asset.kind == "loop"
    assert asset.asset.tags == ["loop"]
    assert asset.source_file == "collections/loops.toml"
    assert asset.source_pointer == "/assets/0"
    assert asset.source_line is not None and asset.source_line > 0


def test_glob_exclude_and_missing_asset_warning(tmp_path: Path) -> None:
    root = make_pack(
        tmp_path / "pack",
        collection=basic_collection(),
        files={"assets/drums/kick-01.wav": b"kick"},
    )
    _write(
        root / "collections/_draft.yaml",
        yaml.safe_dump(
            {
                "schema_version": 1,
                "collection": {"id": "drafts"},
                "assets": [{"id": "draft", "name": "Draft", "path": "x.wav", "kind": "fx"}],
            }
        ),
    )
    result = PackValidator().validate(root)
    assert result.ok
    codes = [d.code for d in result.warnings]
    assert "PACK_MISSING_FILE" in codes
    assert len(result.warnings) == 1
    pack = load_pack(root)
    assert len(pack.assets) == 2
    assert pack.get_asset("draft") is None
    snare = pack.get_asset("snare-01")
    assert snare is not None
    assert snare.available is False
    assert snare.sha256 is None


def test_manifest_discovery_errors(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(PackValidationError) as exc:
        load_pack(empty)
    assert exc.value.diagnostics[0].code == "PACK_MISSING_FILE"
    _write(empty / "pack.yaml", DEFAULT_MANIFEST)
    _write(empty / "pack.toml", DEFAULT_MANIFEST)
    with pytest.raises(PackValidationError) as exc:
        load_pack(empty)
    assert exc.value.diagnostics[0].code == "PACK_DUPLICATE_MANIFEST"
    with pytest.raises(PackValidationError):
        load_pack(tmp_path / "missing")


def test_unsupported_schema_versions(tmp_path: Path) -> None:
    bad_manifest = DEFAULT_MANIFEST.replace("schema_version = 1", "schema_version = 2")
    root = make_pack(
        tmp_path / "pack",
        manifest_text=bad_manifest,
        collection=basic_collection(),
        files={"assets/drums/kick-01.wav": b"k"},
    )
    with pytest.raises(PackValidationError) as exc:
        load_pack(root)
    assert exc.value.diagnostics[0].code == "PACK_UNSUPPORTED_SCHEMA"
    bad_collection = basic_collection()
    bad_collection["schema_version"] = 2
    root2 = make_pack(
        tmp_path / "pack2",
        collection=bad_collection,
        files={"assets/drums/kick-01.wav": b"k"},
    )
    with pytest.raises(PackValidationError) as exc:
        load_pack(root2)
    assert any(d.code == "PACK_UNSUPPORTED_SCHEMA" for d in exc.value.diagnostics)


def test_strict_schema_rejections(tmp_path: Path) -> None:
    cases = [
        ("extra manifest key", DEFAULT_MANIFEST + "\nunknown = true\n", "PACK_INVALID_MANIFEST"),
        (
            "extra pack key",
            DEFAULT_MANIFEST.replace('version = "1.0.0"', 'version = "1.0.0"\nbogus = 1'),
            "PACK_INVALID_MANIFEST",
        ),
        (
            "bad pack id colon",
            DEFAULT_MANIFEST.replace('id = "acme/demo"', 'id = "acme:demo"'),
            "PACK_INVALID_MANIFEST",
        ),
        (
            "bad pack id uppercase",
            DEFAULT_MANIFEST.replace('id = "acme/demo"', 'id = "Acme/Demo"'),
            "PACK_INVALID_MANIFEST",
        ),
        (
            "missing license",
            DEFAULT_MANIFEST.replace('license = "CC0-1.0"\n', ""),
            "PACK_INVALID_MANIFEST",
        ),
        (
            "bad glob parent",
            DEFAULT_MANIFEST.replace(
                'include = ["collections/**/*.yaml", "collections/**/*.yml", "collections/**/*.toml"]',
                'include = ["../outside/*.yaml"]',
            ),
            "PACK_INVALID_MANIFEST",
        ),
        (
            "absolute assets root",
            DEFAULT_MANIFEST.replace('root = "assets"', 'root = "/tmp"'),
            "PACK_INVALID_MANIFEST",
        ),
    ]
    for index, (label, manifest, expected_code) in enumerate(cases):
        root = make_pack(
            tmp_path / f"case{index}",
            manifest_text=manifest,
            collection=basic_collection(),
            files={"assets/drums/kick-01.wav": b"k"},
        )
        with pytest.raises(PackValidationError, match="validation failed") as exc:
            load_pack(root)
        assert any(d.code == expected_code for d in exc.value.diagnostics), label


def test_collection_and_asset_schema_rejections(tmp_path: Path) -> None:
    # collection top-level uses assets, not samples
    coll = basic_collection()
    coll["samples"] = coll.pop("assets")
    root = make_pack(tmp_path / "samples-key", collection=coll)
    result = PackValidator().validate(root)
    assert not result.ok
    assert any(d.code == "PACK_INVALID_COLLECTION" for d in result.errors)

    # extra collection metadata key forbidden
    coll = basic_collection()
    coll["collection"]["bogus"] = 1
    result = PackValidator().validate(make_pack(tmp_path / "coll-extra", collection=coll))
    assert not result.ok

    # defaults cannot define id or path
    for key in ("id", "path"):
        coll = basic_collection()
        coll["defaults"][key] = "bad"
        result = PackValidator().validate(make_pack(tmp_path / f"default-{key}", collection=coll))
        assert not result.ok
        assert any(d.code == "PACK_INVALID_DEFAULTS" for d in result.errors)

    # nested strict object rejects unknown key
    coll = basic_collection()
    coll["assets"][0]["music"]["bogus"] = 1
    result = PackValidator().validate(make_pack(tmp_path / "nested-extra", collection=coll))
    assert not result.ok

    # duplicate asset ids across collections
    root = make_pack(
        tmp_path / "dup",
        collection=basic_collection(),
        files={"assets/drums/kick-01.wav": b"k"},
    )
    other = basic_collection()
    other["collection"]["id"] = "drums.other"
    other["assets"] = [other["assets"][0]]
    _write(root / "collections/other.yaml", yaml.safe_dump(other))
    with pytest.raises(PackValidationError) as exc:
        load_pack(root)
    assert any(d.code == "PACK_DUPLICATE_ASSET_ID" for d in exc.value.diagnostics)
    assert any("kick-01" in d.message for d in exc.value.diagnostics)

    # duplicate collection ids
    root = make_pack(tmp_path / "dup-coll", collection=basic_collection())
    other = basic_collection()
    other["assets"] = [other["assets"][1]]
    _write(root / "collections/other.yaml", yaml.safe_dump(other))
    result = PackValidator().validate(root)
    assert not result.ok
    assert any(d.code == "PACK_DUPLICATE_COLLECTION_ID" for d in result.errors)

    # bad asset fields
    coll = basic_collection()
    coll["assets"][0]["kind"] = "invalid-kind"
    result = PackValidator().validate(make_pack(tmp_path / "bad-kind", collection=coll))
    assert not result.ok
    coll = basic_collection()
    coll["assets"][0]["id"] = "bad:id"
    result = PackValidator().validate(make_pack(tmp_path / "bad-id", collection=coll))
    assert not result.ok
    coll = basic_collection()
    coll["assets"][0]["music"]["midi_note"] = 128
    result = PackValidator().validate(make_pack(tmp_path / "bad-midi", collection=coll))
    assert not result.ok


@pytest.mark.parametrize(
    "bad_path",
    [
        "/abs/audio.wav",
        "C:/audio.wav",
        "\\\\server\\share\\a.wav",
        "~/a.wav",
        "../escape.wav",
        "a\x00.wav",
    ],
)
def test_asset_path_security_rejections(tmp_path: Path, bad_path: str) -> None:
    coll = basic_collection()
    coll["assets"][0]["path"] = bad_path
    root = make_pack(tmp_path / "badpath", collection=coll)
    result = PackValidator().validate(root)
    assert not result.ok
    assert any(d.code == "PACK_INVALID_PATH" for d in result.errors)


def test_symlink_escape_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"outside")
    root = make_pack(
        tmp_path / "symlink",
        collection=basic_collection(),
    )
    assets_dir = root / "assets" / "drums"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "kick-01.wav").symlink_to(outside)
    (root / "assets/drums/snare-01.wav").write_bytes(b"snare")
    result = PackValidator().validate(root)
    assert not result.ok
    assert any(d.code == "PACK_INVALID_PATH" for d in result.errors)

    # collection symlink escaping pack root
    root2 = make_pack(tmp_path / "symlink-collection", manifest_text=DEFAULT_MANIFEST)
    (root2 / "collections").mkdir(parents=True, exist_ok=True)
    external_collection = tmp_path / "external.yaml"
    external_collection.write_text(yaml.safe_dump(basic_collection()), encoding="utf-8")
    (root2 / "collections/drums.yaml").symlink_to(external_collection)
    result2 = PackValidator().validate(root2)
    assert not result2.ok
    assert any(d.code == "PACK_INVALID_PATH" for d in result2.errors)


def test_assets_root_parent_allows_metadata_linked_pack(tmp_path: Path) -> None:
    linked = tmp_path / "itsyou"
    linked.mkdir()
    (linked / "kick.wav").write_bytes(b"linked-audio")
    manifest = DEFAULT_MANIFEST.replace('root = "assets"', 'root = "../itsyou"')
    coll = basic_collection()
    coll["assets"] = [
        {
            "id": "linked-kick",
            "name": "Linked Kick",
            "path": "kick.wav",
            "kind": "one-shot",
        }
    ]
    root = make_pack(tmp_path / "pack", manifest_text=manifest, collection=coll)
    pack = load_pack(root)
    asset = pack.get_asset("linked-kick")
    assert asset is not None
    assert asset.available is True
    assert asset.resolved_path == (linked / "kick.wav").resolve()


def test_verify_hashes_option(tmp_path: Path) -> None:
    content = b"hash me"
    digest = hashlib.sha256(content).hexdigest()
    coll = basic_collection()
    coll["assets"][0]["audio"]["sha256"] = digest
    coll["assets"] = [coll["assets"][0]]
    manifest = DEFAULT_MANIFEST.replace("verify_hashes = false", "verify_hashes = true")
    root = make_pack(
        tmp_path / "verify",
        manifest_text=manifest,
        collection=coll,
        files={"assets/drums/kick-01.wav": content},
    )
    assert PackValidator().validate(root).ok
    coll_bad = basic_collection()
    coll_bad["assets"][0]["audio"]["sha256"] = "0" * 64
    coll_bad["assets"] = [coll_bad["assets"][0]]
    root_bad = make_pack(
        tmp_path / "verify-bad",
        manifest_text=manifest,
        collection=coll_bad,
        files={"assets/drums/kick-01.wav": content},
    )
    result = PackValidator().validate(root_bad)
    assert not result.ok
    assert any(d.code == "PACK_HASH_MISMATCH" for d in result.errors)
    # malformed hash syntax is rejected by schema
    coll_syntax = basic_collection()
    coll_syntax["assets"][0]["audio"]["sha256"] = "abc"
    coll_syntax["assets"] = [coll_syntax["assets"][0]]
    root_syntax = make_pack(tmp_path / "hash-syntax", collection=coll_syntax)
    assert not PackValidator().validate(root_syntax).ok


def test_malformed_files_errors(tmp_path: Path) -> None:
    root = make_pack(tmp_path / "bad-toml", manifest_text="schema_version = [")
    with pytest.raises(PackValidationError) as exc:
        load_pack(root)
    assert exc.value.diagnostics[0].code == "PACK_INVALID_MANIFEST"

    root2 = make_pack(tmp_path / "bad-yaml", manifest_text=DEFAULT_MANIFEST)
    _write(root2 / "collections/broken.yaml", "schema_version: [")
    with pytest.raises(PackValidationError) as exc:
        load_pack(root2)
    assert any(d.code == "PACK_INVALID_COLLECTION" for d in exc.value.diagnostics)


# ---- registry -----------------------------------------------------------


def _sample_pack(root: Path, pack_id: str = "acme/demo") -> Path:
    manifest = DEFAULT_MANIFEST.replace('id = "acme/demo"', f'id = "{pack_id}"')
    return make_pack(
        root,
        manifest_text=manifest,
        collection=basic_collection(),
        files={
            "assets/drums/kick-01.wav": b"kick",
            "assets/drums/snare-01.wav": b"snare",
        },
    )


def test_registry_add_list_info_remove_and_persistence(tmp_path: Path) -> None:
    pack_a = _sample_pack(tmp_path / "pack-a")
    pack_b = _sample_pack(tmp_path / "pack-b", "acme/other")
    registry = PackRegistry()
    assert registry.packs_file == tmp_path / "config" / "packs.toml"
    assert registry.list_packs() == []
    assert registry.freshness == "auto"

    entry = registry.add("acme/demo", pack_a, priority=10)
    assert entry.id == "acme/demo"
    assert entry.source == str(pack_a.resolve())
    assert entry.source_type == "local"
    assert entry.priority == 10
    registry.add(pack_b)  # single argument derives id from manifest
    listed = registry.list_packs()
    assert [e.id for e in listed] == ["acme/demo", "acme/other"]
    assert registry.info("acme/demo").path == pack_a.resolve()
    text = (tmp_path / "config/packs.toml").read_text(encoding="utf-8")
    assert "schema_version = 1" in text
    assert "[[packs]]" in text
    assert 'source_type = "local"' in text

    # re-adding same id/source updates fields
    updated = registry.add("acme/demo", pack_a, priority=5, enabled=False)
    assert updated.priority == 5
    assert registry.info("acme/demo").enabled is False
    assert registry.enable("acme/demo").enabled is True
    assert registry.disable("acme/demo").enabled is False
    assert registry.disable("acme/demo").enabled is False

    registry.set_freshness("strict")
    assert registry.freshness == "strict"
    registry.set_freshness("auto")

    # different source for same id is a conflict
    pack_c = _sample_pack(tmp_path / "pack-c")
    with pytest.raises(PackConflictError):
        registry.add("acme/demo", pack_c)

    registry.remove("acme/other")
    with pytest.raises(PackNotFoundError):
        registry.remove("acme/other")
    with pytest.raises(PackNotFoundError):
        registry.info("acme/other")
    assert [e.id for e in PackRegistry().list_packs()] == ["acme/demo"]


def test_registry_add_validation_and_config_errors(tmp_path: Path) -> None:
    registry = PackRegistry()
    bad = make_pack(
        tmp_path / "bad",
        manifest_text=DEFAULT_MANIFEST.replace('id = "acme/demo"', 'id = "acme:bad"'),
        collection=basic_collection(),
    )
    with pytest.raises(PackValidationError):
        registry.add(bad)
    root = make_pack(
        tmp_path / "good",
        manifest_text=DEFAULT_MANIFEST.replace('id = "acme/demo"', 'id = "acme/good"'),
        collection=basic_collection(),
    )
    with pytest.raises(PackValidationError):
        registry.add("acme/wrong", root)
    with pytest.raises(PackValidationError):
        registry.add("not/a/valid/id", root)

    # hand-edited duplicate id with different source is a conflict on read
    _write(
        tmp_path / "config/packs.toml",
        'schema_version = 1\n[[packs]]\nid = "acme/demo"\nsource = "/a"\n'
        'source_type = "local"\n[[packs]]\nid = "acme/demo"\nsource = "/b"\n'
        'source_type = "local"\n',
    )
    with pytest.raises(PackConflictError):
        registry.list_packs()
    _write(tmp_path / "config/packs.toml", "schema_version = 2\n")
    with pytest.raises(PackValidationError):
        registry.list_packs()


# ---- compiler and catalog ----------------------------------------------


def _catalog_env() -> tuple[PackRegistry, Path]:
    registry = PackRegistry()
    cache = Path(registry.config_dir).parent / "cache"
    return registry, cache


def test_compile_incremental_rebuild_remove_and_atomic_failure(tmp_path: Path) -> None:
    pack_root = _sample_pack(tmp_path / "demo")
    registry = PackRegistry()
    registry.add("acme/demo", pack_root)
    cache = tmp_path / "cache"
    compiler = PackCompiler(cache)
    result = compiler.compile(registry)
    assert result.catalog_generation == 1
    assert result.built == ["acme/demo"]
    assert result.skipped == []
    assert result.catalog_path == cache / "catalog.sqlite"
    assert result.catalog_path.is_file()
    with sqlite3.connect(result.catalog_path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {
            "packs",
            "collections",
            "assets",
            "tags",
            "asset_tags",
            "source_files",
            "build_state",
            "assets_fts",
            "asset_relations",
        } <= tables
        assert conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM build_state").fetchone()[0] >= 3
        # FTS query works
        fts = conn.execute(
            "SELECT COUNT(*) FROM assets_fts WHERE assets_fts MATCH 'kick'"
        ).fetchone()[0]
        assert fts == 1
    with pack_db.connect(result.catalog_path) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1

    # unchanged compile skips and increments generation
    second = compiler.compile(registry)
    assert second.skipped == ["acme/demo"]
    assert second.built == []
    assert second.catalog_generation == 2
    assert not compiler.is_stale(registry)

    # edit collection: adds an asset; stale detection and incremental rebuild
    collection = basic_collection()
    collection["assets"].append(
        {
            "id": "hat-01",
            "name": "Hat 01",
            "path": "drums/hat-01.wav",
            "instrument": "drums.hat",
            "tags": ["hat"],
            "music": {"bpm": 90, "key": "C major"},
        }
    )
    make_pack(
        pack_root,
        collection=collection,
        files={
            "assets/drums/kick-01.wav": b"kick",
            "assets/drums/snare-01.wav": b"snare",
            "assets/drums/hat-01.wav": b"hat",
        },
    )
    assert compiler.is_stale(registry)
    third = compiler.compile(registry)
    assert third.built == ["acme/demo"]
    assert third.catalog_generation == 3
    catalog = Catalog(cache, registry=registry)
    assert catalog.search(text="hat").total == 1

    # breaking source leaves last valid catalog intact
    _write(pack_root / "collections/drums.yaml", "schema_version: 9\n")
    with pytest.raises(PackValidationError):
        compiler.compile(registry)
    fresh = Catalog(cache, registry=registry, freshness="manual")
    assert fresh.search(limit=100).total == 3
    assert fresh.catalog_generation == 3

    # restore and remove pack from registry -> rows deleted
    make_pack(pack_root, collection=collection)
    registry.remove("acme/demo")
    assert compiler.is_stale(registry)
    removed = compiler.compile(registry)
    assert removed.removed == ["acme/demo"]
    assert Catalog(cache, registry=registry, freshness="manual").search(limit=100).total == 0


def test_search_filters_ranking_and_results(tmp_path: Path) -> None:
    kick = b"kick"
    pack_root = _sample_pack(tmp_path / "demo")
    registry = PackRegistry()
    registry.add("acme/demo", pack_root)
    compiler = PackCompiler(tmp_path / "cache")
    compiler.compile(registry)
    catalog = Catalog(tmp_path / "cache", registry=registry)
    pack = load_pack(pack_root)
    kick_sha = hashlib.sha256(kick).hexdigest()
    assert pack.get_asset("kick-01") is not None

    result = catalog.search(text="kick")
    assert isinstance(result, object)
    assert result.total == 1
    hit = result.results[0]
    assert hit.uid == "acme/demo:kick-01"
    assert hit.id == hit.uid
    assert hit.pack_id == "acme/demo"
    assert hit.asset_id == "kick-01"
    assert hit.collection_id == "drums.kicks"
    assert hit.metadata["legacy_field"] == {"nested": True}
    assert hit.metadata["audio"]["sample_rate"] == 48000
    assert hit.available is True
    assert Path(hit.path).is_absolute()
    assert hit.path == str((pack_root / "assets/drums/kick-01.wav").resolve())
    assert hit.source_file == "collections/drums.yaml"
    assert hit.source_pointer == "/assets/0"
    assert hit.source_line is not None
    assert "tag:kick" in hit.match_reasons
    assert hit.score > 0
    assert hit.source["source_file"] == "collections/drums.yaml"

    # structured filters
    assert catalog.search(instrument="drums.kick").total == 1
    assert catalog.search(instrument="DRUMS.KICK").total == 1
    assert catalog.search(category="drums").total == 2
    assert catalog.search(kind="one-shot").total == 2
    assert catalog.search(kind="loop").total == 0
    assert catalog.search(chord="C#maj7").total == 1
    assert catalog.search(tags=["kick", "soft"]).total == 1
    assert catalog.search(tags=["kick", "snare"]).total == 0
    assert catalog.search(pack_ids=["acme/demo"]).total == 2
    assert catalog.search(pack_ids=["other/pack"]).total == 0
    assert catalog.search(collection_ids=["drums.kicks"]).total == 2
    assert catalog.search(collection_ids=["none"]).total == 0

    # bpm tolerance (default bpm=90 from defaults for both)
    assert catalog.search(bpm=90).total == 2
    assert catalog.search(bpm=92, bpm_tolerance=2).total == 2
    assert catalog.search(bpm=92, bpm_tolerance=1).total == 0

    # enharmonic key matching (both assets are pitch class 1 major)
    assert catalog.search(key="Db major").total == 2
    assert catalog.search(key="C# major").total == 2
    assert catalog.search(key="C major").total == 0

    # verified / qc_passed / loopable never treat missing values as passed
    assert catalog.search(verified=True).total == 1
    assert catalog.search(verified=False).total == 1
    assert catalog.search(qc_passed=True).total == 1
    assert catalog.search(qc_passed=False).total == 1
    assert catalog.search(loopable=True).total == 1
    assert catalog.search(loopable=False).total == 1

    # availability reflects current filesystem even after compile
    assert catalog.search(available=True).total == 2
    (pack_root / "assets/drums/snare-01.wav").unlink()
    assert catalog.search(available=True).total == 1
    assert catalog.search(available=False).total == 1

    # limit/offset/total
    all_results = catalog.search(limit=1, offset=0)
    assert all_results.total == 2
    assert len(all_results.results) == 1
    page2 = catalog.search(limit=1, offset=1)
    assert len(page2.results) == 1
    assert page2.results[0].uid != all_results.results[0].uid

    # plain text tokens are safe (no raw FTS/SQL operators)
    assert catalog.search(text='"kick" OR *').total == 1
    assert catalog.search(text="'; DROP TABLE assets; --").total == 0
    assert catalog.search(text="*").total == 0

    # get_asset / source / path / resolver
    info = catalog.get_asset("acme/demo:kick-01")
    assert info is not None
    assert info["uid"] == "acme/demo:kick-01"
    assert info["metadata"]["legacy_field"] == {"nested": True}
    assert info["path"] == str((pack_root / "assets/drums/kick-01.wav").resolve())
    assert info["sha256"] == kick_sha
    assert catalog.get_asset("acme/demo:missing") is None
    assert catalog.get_sample("acme/demo:kick-01")["asset_id"] == "kick-01"
    assert catalog.sample_path("acme/demo:kick-01") == Path(info["path"])
    with pytest.raises(PackNotFoundError):
        catalog.sample_path("acme/demo:snare-01")
    assert (
        catalog.sample_path("acme/demo:snare-01", require_available=False)
        == Path(pack_root / "assets/drums/snare-01.wav").resolve()
    )
    source = catalog.source("acme/demo:kick-01")
    assert source["source_pointer"] == "/assets/0"
    assert Path(source["source_path"]).is_file()
    with pytest.raises(PackNotFoundError):
        catalog.source("acme/demo:unknown")
    with pytest.raises(PackNotFoundError):
        catalog.sample_path("acme/demo:unknown")

    resolver = AssetResolver(catalog)
    assert resolver.path("acme/demo:kick-01") == Path(info["path"])
    assert resolver.get("acme/demo:kick-01")["asset_id"] == "kick-01"
    assert resolver.require("acme/demo:kick-01")["uid"] == "acme/demo:kick-01"
    assert resolver.is_available("acme/demo:kick-01") is True
    assert resolver.is_available("acme/demo:snare-01") is False
    with pytest.raises(PackNotFoundError):
        resolver.path("acme/demo:snare-01")
    verify = resolver.verify("acme/demo:kick-01")
    assert verify["ok"] is True
    assert verify["actual_sha256"] == kick_sha
    verified_missing = resolver.verify("acme/demo:snare-01")
    assert verified_missing["ok"] is False
    assert verified_missing["available"] is False
    out = resolver.fetch("acme/demo:kick-01", tmp_path / "fetched")
    assert out.read_bytes() == kick
    with pytest.raises(ValueError):
        resolver.fetch("acme/demo:snare-01", tmp_path / "fetched")


def test_legacy_top_level_convenience_normalization(tmp_path: Path) -> None:
    coll = {
        "schema_version": 1,
        "collection": {"id": "legacy.assets"},
        "assets": [
            {
                "id": "legacy-one",
                "name": "Legacy One",
                "path": "legacy.wav",
                "kind": "one-shot",
                "bpm": 123.5,
                "key": "Eb minor",
                "chord": "Ebm",
                "bars": 4,
                "duration": 2.5,
                "sample_rate": 44100,
                "channels": 2,
                "style": "lo-fi",
                "loopable": True,
                "verified": True,
                "qc_passed": True,
                "legacy_provenance": {"old": True},
            }
        ],
    }
    root = make_pack(
        tmp_path / "legacy",
        collection=coll,
        files={"assets/legacy.wav": b"legacy"},
    )
    registry = PackRegistry()
    registry.add("acme/demo", root)
    compiler = PackCompiler(tmp_path / "cache")
    compiler.compile(registry)
    catalog = Catalog(tmp_path / "cache", registry=registry)
    result = catalog.search(text="legacy")
    assert result.total == 1
    hit = result.results[0]
    assert hit.bpm == 123.5
    assert hit.key == "Eb minor"
    assert hit.chord == "Ebm"
    assert hit.metadata["legacy_provenance"] == {"old": True}
    assert catalog.search(bpm=123.5).total == 1
    # enharmonic works same mode: Eb minor and D# minor share pitch_class 3 minor
    assert catalog.search(key="D# minor").total == 1
    info = catalog.get_asset("acme/demo:legacy-one")
    assert info["verified"] is True
    assert info["qc_passed"] is True
    assert info["loopable"] is True
    assert info["style"] == "lo-fi"
    assert info["duration"] == 2.5
    assert info["sample_rate"] == 44100
    assert info["channels"] == 2
    assert catalog.search(verified=True).total == 1
    assert catalog.search(qc_passed=True).total == 1
    assert catalog.search(loopable=True).total == 1


def test_catalog_auto_freshness_strict_and_manual(tmp_path: Path) -> None:
    pack_root = _sample_pack(tmp_path / "demo")
    registry = PackRegistry()
    registry.add("acme/demo", pack_root)
    cache = tmp_path / "cache"
    catalog = Catalog(cache, registry=registry)
    # auto builds on first read
    assert catalog.search(limit=100).total == 2
    generation = catalog.catalog_generation
    # editing source makes auto search rebuild before reading
    collection = basic_collection()
    collection["assets"][0]["name"] = "Kick Renamed"
    make_pack(pack_root, collection=collection)
    hit = catalog.search(text="Renamed")
    assert hit.total == 1
    assert catalog.catalog_generation == generation + 1

    # manual mode reads stale data without rebuilding
    make_pack(pack_root, collection=basic_collection())
    manual = Catalog(cache, registry=registry, freshness="manual")
    assert manual.search(limit=100).total == 2
    assert manual.catalog_generation == generation + 1
    with pytest.raises(StaleCatalogError):
        Catalog(tmp_path / "missing-cache", registry=registry, freshness="strict").search()

    # strict mode refuses stale catalog
    strict = Catalog(cache, registry=registry, freshness="strict")
    with pytest.raises(StaleCatalogError):
        strict.search()
    strict.ensure_fresh(force=True)
    assert strict.search(limit=100).total == 2

    mode_registry = PackRegistry()
    for mode in ("auto", "strict", "manual"):
        mode_registry.set_freshness(mode)
        assert mode_registry.freshness == mode


def test_fts_fallback_like_when_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pack_db, "detect_fts5", lambda: False)
    root = _sample_pack(tmp_path / "demo")
    registry = PackRegistry()
    registry.add("acme/demo", root)
    cache = tmp_path / "cache"
    compiler = PackCompiler(cache)
    compiler.compile(registry)
    with sqlite3.connect(cache / "catalog.sqlite") as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "assets_fts" not in tables
    catalog = Catalog(cache, registry=registry)
    assert catalog.search(text="kick").total == 1
    assert catalog.search(text="soft").total == 1
    assert catalog.search(text="nothing").total == 0


def test_pack_stats_and_packs(tmp_path: Path) -> None:
    root = _sample_pack(tmp_path / "demo")
    registry = PackRegistry()
    registry.add("acme/demo", root)
    compiler = PackCompiler(tmp_path / "cache")
    compiler.compile(registry)
    catalog = Catalog(tmp_path / "cache", registry=registry)
    packs = catalog.packs()
    assert len(packs) == 1
    assert packs[0]["pack_id"] == "acme/demo"
    assert packs[0]["enabled"] is True
    stats = catalog.stats()
    assert stats["packs"] == 1
    assert stats["collections"] == 1
    assert stats["assets"] == 2
    assert stats["tags"] > 0
    assert stats["by_kind"]["one-shot"] == 2


def test_disabled_pack_excluded_and_reenabled(tmp_path: Path) -> None:
    root = _sample_pack(tmp_path / "demo")
    registry = PackRegistry()
    registry.add("acme/demo", root)
    cache = tmp_path / "cache"
    compiler = PackCompiler(cache)
    compiler.compile(registry)
    catalog = Catalog(cache, registry=registry)
    assert catalog.search(limit=100).total == 2
    registry.disable("acme/demo")
    assert catalog.search(limit=100).total == 0
    registry.enable("acme/demo")
    assert catalog.search(limit=100).total == 2
