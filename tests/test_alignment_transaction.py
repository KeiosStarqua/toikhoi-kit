"""Alignment XML writer, backup and transaction tests."""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from toikhoi_kit.core import SUPERCLOCK_PER_SECOND, AudioBuffer
from toikhoi_kit.daw.ardour import ArdourSession
from toikhoi_kit.daw.ardour.alignment_writer import (
    create_region_audio,
    fingerprint_session,
    read_plan_operations,
    replace_region_source,
    set_region_position,
    shift_region,
    validate_session_references,
    validate_staged_session,
)
from toikhoi_kit.daw.ardour.transaction import (
    alignment_root,
    check_session_fingerprint,
    commit_alignment_transaction,
    create_session_backup,
    latest_backup,
    list_backups,
    restore_alignment_backup,
    rollback_alignment_transaction,
    stage_alignment_operations,
    validate_session_fingerprint,
)

SPS = SUPERCLOCK_PER_SECOND


def _seconds_sc(seconds: float) -> int:
    return round(seconds * SPS)


def _tone(seconds: float, channels: int, freq: float = 220.0) -> AudioBuffer:
    frames = round(seconds * 48000)
    t = np.arange(frames, dtype=np.float32) / 48000
    rows = [
        np.sin(2 * np.pi * freq * (index + 1) * t).astype(np.float32) for index in range(channels)
    ]
    return AudioBuffer(np.stack(rows), 48000)


SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" sample-rate="48000" name="demo" uuid="fixed-uuid">
  <ProgramVersion created-with="Ardour 9.11" modified-with="Ardour 9.11"/>
  <Config>
    <Option name="audio-search-path" value="{audio}"/>
  </Config>
  <Sources>
    <Source name="drums.wav" type="audio" id="101" channel="0" gain="1"/>
    <Source name="drums.wav" type="audio" id="102" channel="1" gain="1"/>
    <Source name="bass.wav" type="audio" id="103" channel="0" gain="1"/>
  </Sources>
  <Routes>
    <Route id="1" name="Master" default-type="audio" active="1">
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="2" value="0"/>
    </Route>
    <Route id="20" name="Drums" default-type="audio" active="1">
      <MuteMaster muted="0"/>
      <Processor id="30" name="Amp" active="1" type="amp">
        <Automation>
          <AutomationList automation-id="gain" id="31" interpolation-style="Linear" time-domain="AudioTime" state="On">
            <events>a0 0.5
a282240000 1.0</events>
          </AutomationList>
        </Automation>
        <Controllable name="gaincontrol" id="32" value="0.5"/>
      </Processor>
      <Processor id="40" name="ACE EQ" active="1" type="lv2" unique-id="urn:ardour:a-eq" count="2"/>
    </Route>
    <Route id="50" name="Bass" default-type="audio" active="1">
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="51" value="0"/>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="200" name="Drums.1" type="audio" orig-track-id="20">
      <Region name="loop_a" muted="0" start="a0" length="a282240000@a141120000" scale-amplitude="1" id="301" type="audio" source-0="101" source-1="102" master-source-0="101" master-source-1="102" channels="2"/>
      <Region name="loop_b" muted="1" start="a0" length="a141120000@a0" scale-amplitude="1" id="302" type="audio" source-0="101" source-1="102" channels="2" locked="1"/>
    </Playlist>
    <Playlist id="201" name="Bass.1" type="audio" orig-track-id="50">
      <Region name="bass_whole" muted="0" start="a0" length="a141120000@a0" scale-amplitude="1" id="303" type="audio" source-0="103" channels="1"/>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="282240000">
    <Tempos>
      <Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Tempos>
    <Meters>
      <Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Meters>
  </TempoMap>
</Session>
"""


def make_session(tmp_path: Path, name: str = "demo") -> tuple[Path, Path, Path]:
    session_dir = tmp_path / name
    audio_dir = session_dir / "interchange" / name / "audiofiles"
    audio_dir.mkdir(parents=True)
    _tone(0.1, 2).save(audio_dir / "drums.wav")
    _tone(0.1, 1, freq=110.0).save(audio_dir / "bass.wav")
    (session_dir / "instant.xml").write_text(
        '<instant><LastUsedSnapshot name="demo"/></instant>\n', encoding="utf-8"
    )
    session_file = session_dir / f"{name}.ardour"
    session_file.write_text(SESSION_XML.format(audio=str(audio_dir)), encoding="utf-8")
    return session_dir, session_file, audio_dir


def _region_element(session_file: Path, region_id: int) -> ET.Element:
    root = ET.parse(session_file).getroot()
    for region in root.findall(".//Region"):
        if region.get("id") == str(region_id):
            return region
    raise AssertionError(f"region {region_id} not found")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_fingerprint_and_position_edits_preserve_session(tmp_path: Path) -> None:
    session_dir, session_file, _ = make_session(tmp_path)
    original_bytes = session_file.read_bytes()
    original_fp = fingerprint_session(session_dir)
    assert original_fp.startswith("sha256:")
    assert original_fp == fingerprint_session(session_file)
    assert original_fp == "sha256:" + hashlib.sha256(original_bytes).hexdigest()

    set_region_position(session_dir, 301, 0.75)
    assert fingerprint_session(session_dir) != original_fp
    region = _region_element(session_file, 301)
    assert region.get("length") == f"a{_seconds_sc(1.0)}@a{_seconds_sc(0.75)}"
    assert region.get("start") == "a0"
    assert region.get("source-0") == "101" and region.get("source-1") == "102"
    parsed = {r.id: r for r in ArdourSession(session_dir).regions()}
    assert parsed[301].position_seconds == pytest.approx(0.75)
    assert parsed[301].length_seconds == pytest.approx(1.0)
    assert parsed[301].start_seconds == pytest.approx(0.0)
    assert parsed[302].position_seconds == pytest.approx(0.0)
    assert parsed[303].position_seconds == pytest.approx(0.0)
    root = ET.parse(session_file).getroot()
    assert root.find(".//Route[@name='Drums']/Processor[@id='30']/Automation") is not None
    events = root.find(".//Route[@name='Drums']//AutomationList/events")
    assert events is not None and "a282240000 1.0" in (events.text or "")
    assert root.find(".//Route[@name='Drums']/Processor[@id='40']").get("name") == "ACE EQ"

    shift_region(session_file, 301, -0.25)
    assert _region_element(session_file, 301).get("length") == (
        f"a{_seconds_sc(1.0)}@a{_seconds_sc(0.5)}"
    )
    before_error = session_file.read_bytes()
    with pytest.raises(ValueError, match=">= 0"):
        shift_region(session_dir, 301, -1.0)
    assert session_file.read_bytes() == before_error
    with pytest.raises(ValueError, match="locked"):
        set_region_position(session_dir, 302, 1.0)
    with pytest.raises(ValueError, match="locked"):
        shift_region(session_dir, 302, 0.5)
    with pytest.raises(ValueError, match=">= 0"):
        set_region_position(session_dir, 301, -0.1)
    with pytest.raises(ValueError, match="finite"):
        set_region_position(session_dir, 301, float("nan"))
    with pytest.raises(ValueError, match="region not found"):
        set_region_position(session_dir, 999, 0.5)

    root = ET.parse(session_file).getroot()
    assert set_region_position(root, 301, 1.0) == pytest.approx(1.0)
    assert _region_element(session_file, 301).get("length") == (
        f"a{_seconds_sc(1.0)}@a{_seconds_sc(0.5)}"
    )
    assert root.find(".//Region[@id='301']").get("length") == (
        f"a{_seconds_sc(1.0)}@a{_seconds_sc(1.0)}"
    )

    # Unsupported position time domain and invalid length domain are rejected.
    root = ET.parse(session_file).getroot()
    root.find(".//Region[@id='301']").set("length", f"a{_seconds_sc(1.0)}@b1920")
    ET.ElementTree(root).write(session_file, encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported position time domain"):
        set_region_position(session_dir, 301, 0.25)
    root = ET.parse(session_file).getroot()
    root.find(".//Region[@id='301']").set("length", "c100@a0")
    ET.ElementTree(root).write(session_file, encoding="utf-8")
    with pytest.raises(ValueError):
        set_region_position(session_dir, 301, 0.25)


def test_create_region_audio_unique_and_sources(tmp_path: Path) -> None:
    session_dir, session_file, audio_dir = make_session(tmp_path)
    original_drums = (audio_dir / "drums.wav").read_bytes()
    audio = _tone(0.05, 2, freq=330.0)

    first = create_region_audio(session_dir, 301, audio, name_hint="drums fix")
    assert first["source_ids"] == ["104", "105"]
    first_path = Path(first["path"])
    assert first_path.parent == audio_dir.resolve()
    assert first_path.name.startswith("drums_fix-aligned-")
    assert first_path.is_file()
    loaded = AudioBuffer.load(first_path)
    assert loaded.channels == 2 and loaded.frames == audio.frames
    first_bytes = first_path.read_bytes()
    assert "hash" in first

    root = ET.parse(session_file).getroot()
    added = {
        source.get("id"): source
        for source in root.findall(".//Sources/Source")
        if source.get("id") in ("104", "105")
    }
    assert added["104"].get("name") == first_path.name
    assert added["105"].get("channel") == "1"
    assert (audio_dir / "drums.wav").read_bytes() == original_drums

    second = create_region_audio(session_dir, 301, audio, name_hint="drums fix")
    second_path = Path(second["path"])
    assert second_path != first_path
    assert second_path.name.endswith("-2.wav")
    assert second["source_ids"] == ["106", "107"]
    assert first_path.read_bytes() == first_bytes

    other = create_region_audio(session_dir, 301, _tone(0.05, 1, freq=550.0))
    assert Path(other["path"]).name != first_path.name
    assert len(other["source_ids"]) == 1
    assert (audio_dir / "drums.wav").read_bytes() == original_drums


def test_replace_region_source_updates_refs_and_timing(tmp_path: Path) -> None:
    session_dir, session_file, _ = make_session(tmp_path)
    info = create_region_audio(session_dir, 301, _tone(0.05, 2, freq=440.0))
    new_ids = info["source_ids"]

    result = replace_region_source(
        session_dir,
        301,
        info["path"],
        new_ids,
        new_length_seconds=0.75,
        new_position_seconds=0.25,
        new_source_start_seconds=0.1,
    )
    assert result["source_ids"] == new_ids
    region = _region_element(session_file, 301)
    assert region.get("source-0") == new_ids[0]
    assert region.get("source-1") == new_ids[1]
    assert region.get("source-2") is None
    assert region.get("master-source-0") == new_ids[0]
    assert region.get("master-source-1") == new_ids[1]
    assert region.get("channels") == "2"
    assert region.get("start") == f"a{_seconds_sc(0.1)}"
    assert region.get("length") == f"a{_seconds_sc(0.75)}@a{_seconds_sc(0.25)}"
    parsed = {r.id: r for r in ArdourSession(session_dir).regions()}
    assert parsed[301].position_seconds == pytest.approx(0.25)
    assert parsed[301].length_seconds == pytest.approx(0.75)
    assert parsed[301].source_ids == tuple(new_ids)

    replace_region_source(
        session_dir,
        301,
        info["path"],
        new_ids,
        new_length_seconds=0.5,
    )
    region = _region_element(session_file, 301)
    assert region.get("length") == f"a{_seconds_sc(0.5)}@a{_seconds_sc(0.25)}"
    assert region.get("start") == "a0"

    with pytest.raises(ValueError, match="does not match audio channels"):
        replace_region_source(session_dir, 301, info["path"], [new_ids[0]], 0.5)
    with pytest.raises(ValueError, match="not found in session Sources"):
        replace_region_source(session_dir, 301, info["path"], ["999", "998"], 0.5)
    with pytest.raises(ValueError, match="locked"):
        replace_region_source(session_dir, 302, info["path"], new_ids, 0.5)
    with pytest.raises(FileNotFoundError):
        replace_region_source(session_dir, 301, tmp_path / "missing.wav", new_ids, 0.5)


def test_validate_session_references_and_staged(tmp_path: Path) -> None:
    session_dir, session_file, audio_dir = make_session(tmp_path)
    assert validate_session_references(session_dir) == []

    root = ET.parse(session_file).getroot()
    region = root.find(".//Region[@id='301']")
    assert region is not None
    region.set("source-1", "999")
    region.set("start", "c1")
    region.set("length", "a-5@a-3")
    (audio_dir / "bass.wav").unlink()
    issues = validate_session_references(root)
    codes = {issue["code"] for issue in issues}
    assert "missing_audio_file" in codes
    assert any(issue.get("name") == "bass.wav" for issue in issues)
    assert "missing_source" in codes
    assert "invalid_start" in codes
    assert "negative_length" in codes
    assert "negative_position" in codes
    assert all("message" in issue for issue in issues)

    root = ET.parse(session_file).getroot()
    region = root.find(".//Region[@id='301']")
    assert region is not None
    region.set("start", "a0")
    region.set("length", "c10@a0")
    assert any(i["code"] == "invalid_length" for i in validate_session_references(root))
    region.set("length", "a10@q5")
    assert any(i["code"] == "invalid_position" for i in validate_session_references(root))

    # Staged XML validation resolves the owning session via .toikhoi/alignment.
    (audio_dir / "bass.wav").write_bytes(b"restored-for-validation")
    alignment_dir = alignment_root(session_dir)
    staged_dir = alignment_dir / "transactions" / "tx-test"
    staged_dir.mkdir(parents=True)
    staged_xml = staged_dir / "staged.ardour"
    staged_root = ET.parse(session_file).getroot()
    staged_root.find(".//Region[@id='301']").set("length", "a282240000@a0")
    ET.ElementTree(staged_root).write(staged_xml, encoding="utf-8")
    assert validate_staged_session(staged_xml) == []
    staged_root.find(".//Sources").append(
        ET.Element(
            "Source",
            {"name": "planned.wav", "type": "audio", "id": "900", "channel": "0", "gain": "1"},
        )
    )
    ET.ElementTree(staged_root).write(staged_xml, encoding="utf-8")
    missing = validate_staged_session(staged_xml)
    assert [issue["code"] for issue in missing] == ["missing_audio_file"]
    assert validate_staged_session(staged_xml, allow_missing_audio=["planned.wav"]) == []


def test_read_plan_operations_normalizes_and_validates() -> None:
    ops = read_plan_operations(
        {
            "operations": [
                {"kind": "shift_region", "region_id": 301, "shift_seconds": 1.0},
                {"type": "noop"},
                {"kind": "manual_review"},
            ]
        }
    )
    assert [op["kind"] for op in ops] == ["SHIFT_REGION", "NOOP", "MANUAL_REVIEW"]
    with pytest.raises(ValueError, match="operations"):
        read_plan_operations({})
    with pytest.raises(TypeError, match="mapping"):
        read_plan_operations({"operations": ["bad"]})
    with pytest.raises(ValueError, match="kind"):
        read_plan_operations({"operations": [{"region_id": 1}]})
    with pytest.raises(ValueError, match="unsupported kind"):
        read_plan_operations({"operations": [{"kind": "DELETE_EVERYTHING"}]})


def test_backups_create_increment_list_restore(tmp_path: Path) -> None:
    session_dir, session_file, audio_dir = make_session(tmp_path)
    fresh_dir, fresh_file, _ = make_session(tmp_path, name="fresh")
    with pytest.raises(FileNotFoundError):
        restore_alignment_backup(fresh_dir)

    original_bytes = session_file.read_bytes()
    first = create_session_backup(session_dir, label="initial")
    assert first["backup_id"] == "backup-001"
    assert first["fingerprint"] == fingerprint_session(session_dir)
    datetime.fromisoformat(first["created_at"])
    backup_dir = Path(first["path"])
    assert backup_dir.is_dir()
    assert (backup_dir / session_file.name).read_bytes() == original_bytes
    assert (backup_dir / "instant.xml").is_file()
    assert str(backup_dir / session_file.name) in first["created_files"]
    first_originals = {p.name: p.read_bytes() for p in backup_dir.iterdir() if p.is_file()}

    set_region_position(session_dir, 301, 1.0)
    second = create_session_backup(session_dir)
    assert second["backup_id"] == "backup-002"
    modified_bytes = session_file.read_bytes()
    assert modified_bytes != original_bytes
    assert (backup_dir / session_file.name).read_bytes() == original_bytes
    assert {p.name: p.read_bytes() for p in backup_dir.iterdir() if p.is_file()} == (
        first_originals
    )

    ids = [item["backup_id"] for item in list_backups(session_dir)]
    assert ids == ["backup-001", "backup-002"]
    latest = latest_backup(session_dir)
    assert latest is not None and latest["backup_id"] == "backup-002"

    set_region_position(session_dir, 301, 1.5)
    (session_dir / "instant.xml").write_text("<changed/>", encoding="utf-8")
    sentinel = audio_dir / "keep-me.wav"
    sentinel.write_bytes(b"keep")
    restored = restore_alignment_backup(session_dir, "backup-001")
    assert restored["success"] is True
    assert restored["backup_id"] == "backup-001"
    assert session_file.read_bytes() == original_bytes
    assert (session_dir / "instant.xml").read_text(encoding="utf-8").startswith("<instant>")
    assert sentinel.read_bytes() == b"keep"
    assert {p.name: p.read_bytes() for p in backup_dir.iterdir() if p.is_file()} == (
        first_originals
    )

    set_region_position(session_dir, 301, 1.0)
    restored_latest = restore_alignment_backup(session_dir)
    assert restored_latest["backup_id"] == "backup-002"
    assert session_file.read_bytes() == modified_bytes

    with pytest.raises(FileNotFoundError):
        restore_alignment_backup(session_dir, "backup-999")
    with pytest.raises(FileNotFoundError):
        restore_alignment_backup(fresh_file)


def test_fingerprint_validation(tmp_path: Path) -> None:
    session_dir, session_file, _ = make_session(tmp_path)
    expected = fingerprint_session(session_file)
    assert validate_session_fingerprint(session_dir, expected) is True
    assert validate_session_fingerprint(session_dir, "sha256:" + "0" * 64) is False
    assert validate_session_fingerprint(session_dir, "") is False
    assert check_session_fingerprint(session_file, expected) == expected
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        check_session_fingerprint(session_dir, "sha256:" + "1" * 64)


def test_stage_and_commit_shift_and_noop(tmp_path: Path) -> None:
    session_dir, session_file, _ = make_session(tmp_path)
    original_bytes = session_file.read_bytes()
    plan = {
        "session": {
            "file": str(session_file),
            "fingerprint": fingerprint_session(session_dir),
        },
        "operations": [
            {"kind": "SHIFT_REGION", "region_id": 301, "shift_seconds": 0.25},
            {"kind": "NOOP"},
        ],
    }
    tx = stage_alignment_operations(session_dir, plan)
    assert tx["status"] == "staged"
    assert tx["transaction_id"] == "tx-001"
    assert tx["backup_id"] == "backup-001"
    assert tx["operations"][0]["new_position_seconds"] == pytest.approx(0.75)
    assert session_file.read_bytes() == original_bytes
    manifest_path = Path(tx["transaction_dir"]) / "manifest.json"
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "staged"
    assert (Path(tx["transaction_dir"]) / "staged.ardour").is_file()
    assert (alignment_root(session_dir) / "reports").is_dir()
    assert (alignment_root(session_dir) / "plans").is_dir()
    assert (alignment_root(session_dir) / "cache").is_dir()

    session_file.write_bytes(original_bytes + b"\n")
    with pytest.raises(ValueError, match="stale transaction"):
        commit_alignment_transaction(tx)
    assert tx["status"] == "staged"
    session_file.write_bytes(original_bytes)

    result = commit_alignment_transaction(tx)
    assert result["success"] is True
    assert result["transaction_id"] == "tx-001"
    assert result["backup_id"] == "backup-001"
    assert result["created_files"] == []
    assert len(result["applied_operations"]) == 2
    assert result["fingerprint_after"] == fingerprint_session(session_dir)
    assert result["fingerprint_after"] != tx["fingerprint_before"]
    region = _region_element(session_file, 301)
    assert region.get("length") == f"a{_seconds_sc(1.0)}@a{_seconds_sc(0.75)}"
    assert Path(tx["transaction_dir"]).joinpath("manifest.json").is_file()
    report = alignment_root(session_dir) / "reports" / "tx-001.json"
    assert json.loads(report.read_text(encoding="utf-8"))["status"] == "committed"
    with pytest.raises(ValueError, match="not staged"):
        commit_alignment_transaction(tx)

    stale_plan = {
        "session": {"fingerprint": tx["fingerprint_before"]},
        "operations": [{"kind": "SHIFT_REGION", "region_id": 301, "shift_seconds": 0.1}],
    }
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        stage_alignment_operations(session_dir, stale_plan)


def test_stage_and_commit_stretch_audio_and_provider(tmp_path: Path) -> None:
    session_dir, session_file, audio_dir = make_session(tmp_path)
    original_bytes = session_file.read_bytes()
    drums_hash = _sha(audio_dir / "drums.wav")
    bass_hash = _sha(audio_dir / "bass.wav")
    corrected_file = tmp_path / "corrected.wav"
    _tone(0.05, 2, freq=660.0).save(corrected_file)
    corrected_bytes = corrected_file.read_bytes()

    provider_audio = _tone(0.05, 1, freq=880.0)

    def provider(operation: dict) -> AudioBuffer:
        assert operation["kind"] == "LOCAL_WARP"
        return provider_audio

    plan = {
        "session": {"fingerprint": fingerprint_session(session_dir)},
        "operations": [
            {
                "kind": "GLOBAL_STRETCH",
                "region_id": 301,
                "audio_file": str(corrected_file),
                "length_seconds": 0.2,
                "position_seconds": 0.1,
                "source_start_seconds": 0.02,
            },
            {
                "kind": "LOCAL_WARP",
                "region_id": 303,
                "name_hint": "bass warp",
            },
        ],
    }
    tx = stage_alignment_operations(session_dir, plan, audio_provider=provider)
    assert tx["status"] == "staged"
    assert session_file.read_bytes() == original_bytes
    planned = tx["planned_audio"]
    assert len(planned) == 2
    for item in planned:
        assert Path(item["staged_path"]).is_file()
        assert not Path(item["final_path"]).exists()
        assert Path(item["final_path"]).name.startswith(
            "drums-aligned-" if item["region_id"] == "301" else "bass_warp-aligned-"
        )
        assert item["source_ids"] == [
            f"{int(item['source_ids'][0]) + n}" for n in range(len(item["source_ids"]))
        ]
    assert planned[0]["source_ids"] == ["104", "105"]
    assert planned[1]["source_ids"] == ["106"]

    result = commit_alignment_transaction(tx)
    assert result["success"] is True
    assert len(result["created_files"]) == 2
    for item in planned:
        final_path = Path(item["final_path"])
        assert final_path.is_file()
        assert final_path in [Path(p) for p in result["created_files"]]
        assert final_path.parent == audio_dir.resolve()
    assert Path(planned[0]["final_path"]).read_bytes() == corrected_bytes
    assert _sha(audio_dir / "drums.wav") == drums_hash
    assert _sha(audio_dir / "bass.wav") == bass_hash

    region_a = _region_element(session_file, 301)
    assert region_a.get("source-0") == "104"
    assert region_a.get("source-1") == "105"
    assert region_a.get("master-source-0") == "104"
    assert region_a.get("master-source-1") == "105"
    assert region_a.get("channels") == "2"
    assert region_a.get("start") == f"a{_seconds_sc(0.02)}"
    assert region_a.get("length") == f"a{_seconds_sc(0.2)}@a{_seconds_sc(0.1)}"
    region_b = _region_element(session_file, 303)
    assert region_b.get("source-0") == "106"
    assert region_b.get("channels") == "1"
    assert region_b.get("length") == f"a{_seconds_sc(provider_audio.duration)}@a0"
    mounted = {
        s.get("id"): s.get("name") for s in ET.parse(session_file).getroot().findall(".//Source")
    }
    assert mounted["104"] == Path(planned[0]["final_path"]).name
    assert mounted["106"] == Path(planned[1]["final_path"]).name
    assert validate_session_references(session_dir) == []

    restored = restore_alignment_backup(session_dir)
    assert session_file.read_bytes() == original_bytes
    for item in planned:
        assert Path(item["final_path"]).is_file()
    assert set(restored["kept_audio_files"]) >= set(result["created_files"])
    assert _sha(audio_dir / "drums.wav") == drums_hash


def test_commit_failure_rolls_back_and_preserves_sources(tmp_path: Path) -> None:
    session_dir, session_file, audio_dir = make_session(tmp_path)
    original_bytes = session_file.read_bytes()
    drums_hash = _sha(audio_dir / "drums.wav")
    bass_hash = _sha(audio_dir / "bass.wav")
    plan = {
        "session": {"fingerprint": fingerprint_session(session_dir)},
        "operations": [
            {"kind": "GLOBAL_STRETCH", "region_id": 301, "shift_seconds": 2.0},
        ],
    }
    # Fix the first operation to use staged audio; region 301 is stereo.
    plan["operations"][0] = {
        "kind": "GLOBAL_STRETCH",
        "region_id": 301,
        "audio_file": str(_tone(0.05, 2, freq=500.0).save(tmp_path / "a.wav")),
    }
    plan["operations"].append(
        {
            "kind": "LOCAL_WARP",
            "region_id": 303,
            "audio_file": str(_tone(0.05, 1, freq=700.0).save(tmp_path / "b.wav")),
        }
    )
    tx = stage_alignment_operations(session_dir, plan)
    first_final = Path(tx["planned_audio"][0]["final_path"])
    second_final = Path(tx["planned_audio"][1]["final_path"])
    blocker = b"existing-file-must-not-be-overwritten"
    second_final.parent.mkdir(parents=True, exist_ok=True)
    second_final.write_bytes(blocker)

    result = commit_alignment_transaction(tx)
    assert result["success"] is False
    assert result["rolled_back"] is True
    assert "overwrite" in result["error"]
    assert result["created_files"] == []
    assert not first_final.exists()
    assert second_final.read_bytes() == blocker
    assert session_file.read_bytes() == original_bytes
    assert result["fingerprint_after"] == tx["fingerprint_before"]
    assert _sha(audio_dir / "drums.wav") == drums_hash
    assert _sha(audio_dir / "bass.wav") == bass_hash
    manifest = json.loads(
        (Path(tx["transaction_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["status"] == "failed"
    assert manifest["rolled_back"] is True


def test_stage_rejects_manual_review_locked_and_stale(tmp_path: Path) -> None:
    session_dir, session_file, _ = make_session(tmp_path)
    fingerprint = fingerprint_session(session_dir)
    tx_root = alignment_root(session_dir) / "transactions"

    manual_plan = {
        "session": {"fingerprint": fingerprint},
        "operations": [{"kind": "MANUAL_REVIEW", "region_id": 301}],
    }
    with pytest.raises(ValueError, match="manual review"):
        stage_alignment_operations(session_dir, manual_plan)
    assert not tx_root.exists() or list(tx_root.iterdir()) == []

    locked_plan = {
        "session": {"fingerprint": fingerprint},
        "operations": [{"kind": "SHIFT_REGION", "region_id": 302, "shift_seconds": 0.5}],
    }
    with pytest.raises(ValueError, match="locked"):
        stage_alignment_operations(session_dir, locked_plan)
    assert not tx_root.exists() or list(tx_root.iterdir()) == []

    with pytest.raises(ValueError, match="missing the session fingerprint"):
        stage_alignment_operations(session_file, {"operations": []})
    stale_plan = {
        "session": {"fingerprint": "sha256:" + "0" * 64},
        "operations": [{"kind": "NOOP"}],
    }
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        stage_alignment_operations(session_dir, stale_plan)
    assert session_file.is_file()


def test_rollback_transaction_restores_xml_and_marks_rolled_back(tmp_path: Path) -> None:
    session_dir, session_file, _audio_dir = make_session(tmp_path)
    original_bytes = session_file.read_bytes()
    plan = {
        "session": {"fingerprint": fingerprint_session(session_dir)},
        "operations": [
            {
                "kind": "GLOBAL_STRETCH",
                "region_id": 301,
                "audio_file": str(_tone(0.05, 2, freq=400.0).save(tmp_path / "x.wav")),
            }
        ],
    }
    tx = stage_alignment_operations(session_dir, plan)
    committed = commit_alignment_transaction(tx)
    assert committed["success"] is True
    created_path = Path(committed["created_files"][0])
    assert created_path.is_file()
    assert session_file.read_bytes() != original_bytes

    rolled = rollback_alignment_transaction(session_dir, transaction_id=tx["transaction_id"])
    assert rolled["success"] is True
    assert rolled["status"] == "rolled_back"
    assert rolled["transaction_id"] == "tx-001"
    assert rolled["backup_id"] == "backup-001"
    assert session_file.read_bytes() == original_bytes
    assert rolled["fingerprint_after"] == tx["fingerprint_before"]
    assert created_path.is_file()
    assert str(created_path) in rolled["kept_audio_files"]
    manifest = json.loads(
        (Path(tx["transaction_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["status"] == "rolled_back"
    assert not (Path(tx["transaction_dir"]) / "staged.ardour").exists()
    with pytest.raises(ValueError, match="not staged"):
        commit_alignment_transaction(tx)
