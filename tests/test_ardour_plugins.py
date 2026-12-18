"""Ardour session XML plugin editing tests (add/remove supported LV2 plugins)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.daw.ardour import (
    SUPPORTED_PLUGINS,
    ArdourSession,
    add_plugin,
    remove_plugin,
)

SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" sample-rate="48000" name="demo" uuid="plugin-test" id-counter="50">
  <Locations>
    <Location id="999" name="mark" start="a0" end="a0" flags="IsMark"/>
  </Locations>
  <Routes>
    <Route id="20" name="Vocals" default-type="audio" active="1">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet" color="0"/>
      <Controllable name="mute" id="21" flags="Toggle,RealTime" value="0"/>
      <Controllable name="solo" id="22" flags="Toggle,RealTime" value="0"/>
      <IO name="Vocals" id="23" direction="Input" default-type="audio"/>
      <Processor id="41" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="42" value="1"/>
      </Processor>
      <Processor id="45" name="ACE Compressor" active="1" type="lv2" unique-id="urn:ardour:a-comp" count="2"/>
      <Processor id="46" name="meter-Vocals" active="1" type="meter"/>
      <Processor id="47" name="Vocals main-outs" active="1" type="main-outs"/>
      <Controllable name="monitor" id="48" flags="Toggle" value="0"/>
    </Route>
  </Routes>
</Session>
"""


@pytest.fixture
def session_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "demo"
    directory.mkdir()
    (directory / "demo.ardour").write_text(SESSION_XML, encoding="utf-8")
    return directory


def _session_file(session_dir: Path) -> Path:
    return session_dir / "demo.ardour"


def _route(session_dir: Path) -> ET.Element:
    root = ET.parse(_session_file(session_dir)).getroot()
    route = root.find("Routes/Route")
    assert route is not None
    return route


def _processor(session_dir: Path, name: str) -> ET.Element:
    for processor in _route(session_dir).findall("Processor"):
        if processor.get("name") == name:
            return processor
    raise AssertionError(f"processor {name!r} not found")


def test_supported_plugin_specs_are_complete() -> None:
    assert set(SUPPORTED_PLUGINS) == {
        "lsp-parametric-eq",
        "lsp-compressor",
        "lsp-deesser",
        "airwindows-consolidated",
        "lsp-limiter",
    }
    for spec in SUPPORTED_PLUGINS.values():
        ports = [param.port for param in spec.parameters]
        symbols = [param.symbol for param in spec.parameters]
        assert len(ports) == len(set(ports))
        assert len(symbols) == len(set(symbols))
        assert spec.uri
        assert spec.channels == 2
    eq_band_0 = {
        param.symbol: param
        for param in SUPPORTED_PLUGINS["lsp-parametric-eq"].parameters
        if param.symbol
        in {"ft_0", "fm_0", "s_0", "xs_0", "xm_0", "f_0", "w_0", "g_0", "q_0", "hue_0"}
    }
    assert {symbol: param.port for symbol, param in eq_band_0.items()} == {
        "ft_0": 28,
        "fm_0": 29,
        "s_0": 30,
        "xs_0": 31,
        "xm_0": 32,
        "f_0": 33,
        "w_0": 34,
        "g_0": 35,
        "q_0": 36,
        "hue_0": 37,
    }
    assert eq_band_0["xm_0"].is_toggle is True
    assert SUPPORTED_PLUGINS["airwindows-consolidated"].parameters == ()


def test_add_plugin_inserts_processor_with_ports_and_ids(session_dir: Path) -> None:
    info = add_plugin(
        session_dir,
        "Vocals",
        "lsp-compressor",
        params={"al": "-21dB", "at": 12, "cr": 3.0, "enabled": True},
    )
    assert info.name == "LSP Compressor"
    assert info.track == "Vocals"
    assert info.type == "lv2"
    assert info.active is True
    assert info.unique_id == "http://lsp-plug.in/plugins/lv2/compressor_stereo"
    # Max existing id is the Location id 999; new ids start at 1000.
    assert info.processor_id == 1000

    route = _route(session_dir)
    names = [processor.get("name") for processor in route.findall("Processor")]
    assert names == [
        "Amp",
        "ACE Compressor",
        "LSP Compressor",
        "meter-Vocals",
        "Vocals main-outs",
    ]
    proc = _processor(session_dir, "LSP Compressor")
    assert proc.get("id") == "1000"
    assert proc.get("unique-id") == "http://lsp-plug.in/plugins/lv2/compressor_stereo"
    assert proc.get("active") == "1"
    assert proc.get("count") == "1"
    assert proc.get("custom") == "0"

    spec = SUPPORTED_PLUGINS["lsp-compressor"]
    ports = {port.get("symbol"): port.get("value") for port in proc.findall("lv2/Port")}
    assert len(ports) == len(spec.parameters)
    assert ports["enabled"] == "1"
    assert ports["al"] == "0.08912509381"
    assert ports["at"] == "12"
    assert ports["cr"] == "3"
    assert ports["g_in"] == "1"

    controls = {control.get("symbol"): control for control in proc.findall("Controllable")}
    assert len(controls) == len(spec.parameters)
    assert controls["enabled"].get("flags") == "Toggle"
    assert controls["al"].get("parameter") == "29"
    assert controls["al"].get("name") == "Attack threshold"
    assert controls["al"].get("value") == "0.08912509381"

    automation = {
        item.get("automation-id"): item.get("interpolation-style")
        for item in proc.findall("Automation/AutomationList")
    }
    assert len(automation) == len(spec.parameters)
    assert automation["parameter-8"] == "Discrete"
    assert automation["parameter-29"] == "Linear"

    assert [(c.get("from"), c.get("to")) for c in proc.findall("InputMap-0/Channelmap")] == [
        ("0", "0"),
        ("1", "1"),
    ]
    assert [(c.get("from"), c.get("to")) for c in proc.findall("OutputMap-0/Channelmap")] == [
        ("0", "0"),
        ("1", "1"),
    ]
    assert proc.find("ConfiguredInput/Channels") is not None
    assert proc.find("ConfiguredInput/Channels").get("count") == "2"
    assert proc.find("ThruMap") is not None

    root = ET.parse(_session_file(session_dir)).getroot()
    ids = [
        int(element.get("id"))
        for element in root.iter()
        if element.get("id") and element.get("id").lstrip("-").isdigit()
    ]
    assert len(ids) == len(set(ids))
    assert int(root.get("id-counter")) == max(ids) + 1
    # Untouched initial processor stays byte-for-byte equivalent structurally.
    ace = _processor(session_dir, "ACE Compressor")
    assert ace.get("unique-id") == "urn:ardour:a-comp"
    assert ace.get("count") == "2"

    reloaded = ArdourSession(session_dir).plugins("Vocals")
    assert {plugin.name for plugin in reloaded} == {"ACE Compressor", "LSP Compressor"}


def test_add_parametric_eq_bands_and_parameter_names(session_dir: Path) -> None:
    info = add_plugin(
        session_dir,
        "Vocals",
        "lsp-parametric-eq",
        name="LSP Parametric EQ (Subtractive)",
        params={
            "ft_0": 2,
            "f_0": 80,
            "g_1": "-2dB",
            "q_1": 1,
            "w_1": 1.3887,
            "Frequency 2": 650,
            "enabled": "on",
        },
    )
    assert info.name == "LSP Parametric EQ (Subtractive)"
    proc = _processor(session_dir, "LSP Parametric EQ (Subtractive)")
    assert proc.get("unique-id") == "http://lsp-plug.in/plugins/lv2/para_equalizer_x8_stereo"
    ports = {port.get("symbol"): port.get("value") for port in proc.findall("lv2/Port")}
    assert ports["enabled"] == "1"
    assert ports["ft_0"] == "2"
    assert ports["f_0"] == "80"
    assert ports["g_1"] == "0.7943282347"
    assert ports["q_1"] == "1"
    assert ports["w_1"] == "1.3887"
    assert ports["f_2"] == "650"
    assert ports["f_7"] == "10000"
    assert ports["hue_7"] == "0.875"
    assert len(ports) == len(SUPPORTED_PLUGINS["lsp-parametric-eq"].parameters)
    controls = {control.get("symbol"): control for control in proc.findall("Controllable")}
    assert controls["f_2"].get("name") == "Frequency 2"
    assert controls["f_2"].get("parameter") == "55"


def test_add_remaining_supported_plugins_and_bypass(session_dir: Path) -> None:
    deesser = add_plugin(session_dir, "Vocals", "lsp-deesser", params={"thresh": "-39dB"})
    limiter = add_plugin(session_dir, "Vocals", "lsp-limiter", params={"th": "-1dB"})
    airwindows = add_plugin(session_dir, "Vocals", "airwindows-consolidated", active=False)
    assert deesser.name == "LSP Deesser"
    assert limiter.name == "LSP Limiter"
    assert airwindows.name == "Airwindows Consolidated"
    assert airwindows.active is False
    assert airwindows.unique_id == ("https://airwindows.com//plugins/Airwindows_Consolidated")
    deesser_ports = {
        port.get("symbol"): port.get("value")
        for port in _processor(session_dir, "LSP Deesser").findall("lv2/Port")
    }
    assert deesser_ports["thresh"] == "0.01122018454"
    limiter_ports = {
        port.get("symbol"): port.get("value")
        for port in _processor(session_dir, "LSP Limiter").findall("lv2/Port")
    }
    assert limiter_ports["th"] == "0.8912509381"
    assert limiter_ports["alr"] == "1"

    air = _processor(session_dir, "Airwindows Consolidated")
    assert air.get("active") == "0"
    assert air.findall("lv2/Port") == []
    assert air.findall("Controllable") == []

    names = [proc.get("name") for proc in _route(session_dir).findall("Processor")]
    assert names == [
        "Amp",
        "ACE Compressor",
        "LSP Deesser",
        "LSP Limiter",
        "Airwindows Consolidated",
        "meter-Vocals",
        "Vocals main-outs",
    ]


def test_add_plugin_replace_and_validation(session_dir: Path) -> None:
    first = add_plugin(session_dir, "Vocals", "lsp-compressor")
    before = _session_file(session_dir).read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        add_plugin(session_dir, "Vocals", "lsp-compressor")
    assert _session_file(session_dir).read_bytes() == before

    replaced = add_plugin(session_dir, "Vocals", "lsp-compressor", params={"cr": 5}, replace=True)
    assert replaced.processor_id > first.processor_id
    assert [p.get("name") for p in _route(session_dir).findall("Processor")].count(
        "LSP Compressor"
    ) == 1
    proc = _processor(session_dir, "LSP Compressor")
    assert proc.get("id") == str(replaced.processor_id)
    ports = {port.get("symbol"): port.get("value") for port in proc.findall("lv2/Port")}
    assert ports["cr"] == "5"
    names = [p.get("name") for p in _route(session_dir).findall("Processor")]
    assert names.index("LSP Compressor") == names.index("ACE Compressor") + 1

    with pytest.raises(ValueError, match="unknown plugin"):
        add_plugin(session_dir, "Vocals", "not-a-plugin")
    with pytest.raises(KeyError, match="Track not found"):
        add_plugin(session_dir, "NoSuchTrack", "lsp-limiter")
    with pytest.raises(ValueError, match="unknown parameter"):
        add_plugin(session_dir, "Vocals", "lsp-limiter", params={"nope": 1})
    with pytest.raises(ValueError, match="toggle"):
        add_plugin(session_dir, "Vocals", "lsp-limiter", params={"enabled": "maybe"})
    with pytest.raises(ValueError, match="finite"):
        add_plugin(session_dir, "Vocals", "lsp-limiter", params={"th": float("nan")})
    with pytest.raises(ValueError, match="display name"):
        add_plugin(session_dir, "Vocals", "lsp-limiter", name="  ")


def test_remove_plugin_by_name_and_id(session_dir: Path) -> None:
    added = add_plugin(session_dir, "Vocals", "lsp-limiter", name="Tail Limiter")
    removed = remove_plugin(session_dir, "Vocals", "Tail Limiter")
    assert removed == added
    assert "Tail Limiter" not in [p.get("name") for p in _route(session_dir).findall("Processor")]

    again = add_plugin(session_dir, "Vocals", "lsp-limiter")
    removed_by_id = remove_plugin(session_dir, "Vocals", again.processor_id)
    assert removed_by_id == again
    with pytest.raises(KeyError, match="plugin not found"):
        remove_plugin(session_dir, "Vocals", "LSP Limiter")
    with pytest.raises(KeyError, match="Track not found"):
        remove_plugin(session_dir, "Nope", "LSP Limiter")


def test_cli_plugin_add_and_remove(session_dir: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "plugin",
            "add",
            str(session_dir),
            "--track",
            "Vocals",
            "--plugin",
            "lsp-limiter",
            "--name",
            "Master Safety",
            "--param",
            "th=-1dB",
            "--param",
            "enabled=true",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    payload = result.stdout
    import json

    data = json.loads(payload)["data"]
    assert data["name"] == "Master Safety"
    assert data["track"] == "Vocals"
    assert data["active"] is True
    assert data["processor_id"] > 999
    proc = _processor(session_dir, "Master Safety")
    ports = {port.get("symbol"): port.get("value") for port in proc.findall("lv2/Port")}
    assert ports["th"] == "0.8912509381"

    inactive = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "plugin",
            "add",
            str(session_dir),
            "--track",
            "Vocals",
            "--plugin",
            "airwindows-consolidated",
            "--inactive",
            "--json",
        ],
    )
    assert inactive.exit_code == 0, inactive.stdout + inactive.stderr
    assert json.loads(inactive.stdout)["data"]["active"] is False
    assert _processor(session_dir, "Airwindows Consolidated").get("active") == "0"

    bad_param = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "plugin",
            "add",
            str(session_dir),
            "--track",
            "Vocals",
            "--plugin",
            "lsp-limiter",
            "--param",
            "broken",
            "--json",
        ],
    )
    assert bad_param.exit_code == 2

    unknown_track = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "plugin",
            "add",
            str(session_dir),
            "--track",
            "Missing",
            "--plugin",
            "lsp-limiter",
            "--json",
        ],
    )
    assert unknown_track.exit_code == 3

    removed = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "plugin",
            "remove",
            str(session_dir),
            "Master Safety",
            "--track",
            "Vocals",
            "--json",
        ],
    )
    assert removed.exit_code == 0, removed.stdout + removed.stderr
    assert json.loads(removed.stdout)["data"]["name"] == "Master Safety"
    assert "Master Safety" not in [p.get("name") for p in _route(session_dir).findall("Processor")]
