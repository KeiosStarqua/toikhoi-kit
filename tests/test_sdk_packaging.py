"""SDK packaging checks: bundled package data, typed marker and package-first lookup."""

from pathlib import Path


def test_sdk_ships_py_typed_marker() -> None:
    import toikhoi_kit

    assert (Path(toikhoi_kit.__file__).resolve().parent / "py.typed").is_file()


def test_presets_prefer_packaged_data(tmp_path: Path, monkeypatch) -> None:
    from toikhoi_kit.rhythm import presets as presets_module

    pkg = tmp_path / "toikhoi_kit"
    (pkg / "rhythm").mkdir(parents=True)
    module_file = pkg / "rhythm" / "presets.py"
    module_file.write_text("", encoding="utf-8")
    drums = pkg / "presets" / "drums"
    drums.mkdir(parents=True)
    (drums / "demo.yaml").write_text(
        "bpm: 100\nbars: 1\ninstruments:\n  kick: [0]\n", encoding="utf-8"
    )
    monkeypatch.setattr(presets_module, "__file__", str(module_file))
    assert presets_module._preset_dir() == drums
    assert presets_module.list_presets() == ["demo"]
    assert presets_module.load_preset("demo").bpm == 100


def test_schemas_prefer_packaged_data(tmp_path: Path, monkeypatch) -> None:
    from toikhoi_kit.cli.commands import schema as schema_module

    pkg = tmp_path / "toikhoi_kit"
    commands = pkg / "cli" / "commands"
    commands.mkdir(parents=True)
    module_file = commands / "schema.py"
    module_file.write_text("", encoding="utf-8")
    schemas = pkg / "schemas"
    schemas.mkdir()
    (schemas / "pack-v1.schema.json").write_text('{"title": "demo"}', encoding="utf-8")
    monkeypatch.setattr(schema_module, "__file__", str(module_file))
    assert schema_module._schemas_dir() == schemas
    assert schema_module._load_schema("pack")["title"] == "demo"
