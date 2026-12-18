"""Ardour OSC client command tests (python-osc, no real sockets)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pythonosc.osc_message import OscMessage
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.daw.ardour import ArdourOSCClient


class FakePythonOscClient:
    def __init__(self) -> None:
        self.sent: list[tuple[str, list[object]]] = []
        self.closed = False

    def send_message(self, address: str, value: list[object]) -> None:
        self.sent.append((address, list(value)))

    def close(self) -> None:
        self.closed = True


def test_client_sends_expected_messages() -> None:
    fake = FakePythonOscClient()
    client = ArdourOSCClient("10.0.0.2", 9999, client=fake)
    client.play()
    client.stop()
    client.save()
    client.goto_start()
    client.set_gain(2, -6.0)
    client.set_mute(2, True)
    client.set_solo(3, False)
    client.set_pan(4, 0.25)
    client.action("Save")

    assert client.host == "10.0.0.2"
    assert client.port == 9999
    assert fake.sent == [
        ("/transport_play", []),
        ("/transport_stop", []),
        ("/save_state", []),
        ("/goto_start", []),
        ("/strip/gain", [2, -6.0]),
        ("/strip/mute", [2, 1]),
        ("/strip/solo", [3, 0]),
        ("/strip/pan_stereo_position", [4, 0.25]),
        ("/access_action", ["Save"]),
    ]
    client.close()
    assert fake.closed


def test_python_osc_encodes_sent_arguments() -> None:
    from pythonosc.osc_message_builder import OscMessageBuilder

    builder = OscMessageBuilder("/strip/gain")
    builder.add_arg(1)
    builder.add_arg(-6.0)
    msg = OscMessage(builder.build().dgram)
    assert msg.address == "/strip/gain"
    assert msg.params[0] == 1
    assert msg.params[1] == pytest.approx(-6.0)


def test_client_validates_arguments() -> None:
    fake = FakePythonOscClient()
    client = ArdourOSCClient(client=fake)
    with pytest.raises(ValueError):
        client.set_gain(0, -3.0)
    with pytest.raises(ValueError):
        client.set_gain(1, float("nan"))
    with pytest.raises(ValueError):
        client.action("")
    with pytest.raises(TypeError):
        client.send("/x", True)
    assert fake.sent == []


def test_cli_osc_gain(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int, tuple[object, ...]]] = []

    class StubClient:
        def __init__(self, host: str, port: int) -> None:
            self.host = host
            self.port = port

        def set_gain(self, strip_id: int, gain_db: float) -> None:
            calls.append(("set_gain", strip_id, (gain_db,)))

        def close(self) -> None:
            pass

    monkeypatch.setattr("toikhoi_kit.daw.ardour.ArdourOSCClient", StubClient)
    result = CliRunner().invoke(
        app,
        [
            "daw",
            "ardour",
            "osc",
            "gain",
            "2",
            "--db",
            "-6",
            "--host",
            "127.0.0.1",
            "--port",
            "3820",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert calls == [("set_gain", 2, (-6.0,))]
    payload = json.loads(result.output)
    assert payload["data"]["address"] == "/strip/gain"
    assert payload["data"]["port"] == 3820


def _write_config(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "ardour9"
    root.mkdir()
    cfg = root / "config"
    cfg.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Ardour>\n"
        "  <Config>\n"
        '    <Option name="preferred_time_domain" value="BeatTime"/>\n'
        "  </Config>\n"
        "  <ControlProtocols>\n"
        '    <Protocol name="Generic MIDI" active="0"/>\n'
        '    <Protocol name="Open Sound Control (OSC)" active="0"/>\n'
        "  </ControlProtocols>\n"
        "</Ardour>\n",
        encoding="utf-8",
    )
    return tmp_path, cfg


def test_osc_config_enable_disable_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from toikhoi_kit.daw.ardour import osc_config_status, set_osc_config

    base, cfg = _write_config(tmp_path)
    monkeypatch.setattr("toikhoi_kit.daw.ardour.osc.ardour_is_running", lambda: False)
    cfg.chmod(0o640)
    original = cfg.read_text(encoding="utf-8")

    assert osc_config_status(cfg).enabled is False
    result = set_osc_config(True, config_path=cfg)
    assert result.enabled is True
    assert result.changed is True
    assert result.running is False
    updated = cfg.read_text(encoding="utf-8")
    assert updated == original.replace(
        'name="Open Sound Control (OSC)" active="0"',
        'name="Open Sound Control (OSC)" active="1" config=""',
    )
    assert (cfg.stat().st_mode & 0o777) == 0o640
    assert osc_config_status(cfg).enabled is True
    assert set_osc_config(True, config_path=cfg).changed is False
    assert set_osc_config(False, config_path=cfg).changed is True
    assert cfg.read_text(encoding="utf-8") == updated.replace(
        'active="1" config=""', 'active="0" config=""'
    )
    assert len(list(base.glob("ardour9/.config.*"))) == 0


def test_osc_config_refuses_running_ardour_and_dry_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from toikhoi_kit.daw.ardour import osc_config_status, set_osc_config

    _, cfg = _write_config(tmp_path)
    original = cfg.read_text(encoding="utf-8")
    monkeypatch.setattr("toikhoi_kit.daw.ardour.osc.ardour_is_running", lambda: True)

    dry = set_osc_config(True, config_path=cfg, dry_run=True)
    assert dry.changed is True
    assert dry.dry_run is True
    assert cfg.read_text(encoding="utf-8") == original
    with pytest.raises(RuntimeError, match="running"):
        set_osc_config(True, config_path=cfg)
    forced = set_osc_config(True, config_path=cfg, force=True)
    assert forced.changed is True
    assert osc_config_status(cfg).running is True
    assert 'name="Open Sound Control (OSC)" active="1" config=""' in cfg.read_text(encoding="utf-8")


def test_osc_config_inserts_missing_protocol_and_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from toikhoi_kit.daw.ardour import osc_config_status, set_osc_config

    monkeypatch.setattr("toikhoi_kit.daw.ardour.osc.ardour_is_running", lambda: False)
    cfg = tmp_path / "config"
    cfg.write_text(
        "<Ardour>\n  <ControlProtocols>\n  </ControlProtocols>\n</Ardour>\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="OSC protocol entry not found"):
        osc_config_status(cfg)
    result = set_osc_config(True, config_path=cfg)
    assert result.changed is True
    assert '    <Protocol name="Open Sound Control (OSC)" active="1" config=""/>' in cfg.read_text(
        encoding="utf-8"
    )
    assert osc_config_status(cfg).enabled is True

    bad = tmp_path / "bad-config"
    bad.write_text("<Ardour/>\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ControlProtocols"):
        set_osc_config(True, config_path=bad)
    missing = tmp_path / "missing" / "config"
    with pytest.raises(FileNotFoundError, match="Ardour config not found"):
        set_osc_config(True, config_path=missing)
    malformed = tmp_path / "malformed"
    malformed.write_text("<Ardour><ControlProtocols>", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid Ardour config XML"):
        set_osc_config(True, config_path=malformed)


def test_cli_osc_config_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base, cfg = _write_config(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
    monkeypatch.setattr("toikhoi_kit.daw.ardour.osc.ardour_is_running", lambda: False)
    runner = CliRunner()

    status = runner.invoke(app, ["daw", "ardour", "osc", "status", "--json"])
    assert status.exit_code == 0, status.output
    assert json.loads(status.output)["data"]["enabled"] is False

    enabled = runner.invoke(app, ["daw", "ardour", "osc", "enable", "--json"])
    assert enabled.exit_code == 0, enabled.output
    payload = json.loads(enabled.output)
    assert payload["data"]["enabled"] is True
    assert payload["data"]["changed"] is True
    assert payload["data"]["config"] == str(cfg)

    disabled = runner.invoke(app, ["daw", "ardour", "osc", "disable", "--dry-run", "--json"])
    assert disabled.exit_code == 0, disabled.output
    assert json.loads(disabled.output)["data"]["dry_run"] is True
    assert 'active="1"' in cfg.read_text(encoding="utf-8")


CONFIG_XML = """<Config>
  <ControlProtocols>
    <Protocol name="Mackie" active="0"/>
    <Protocol name="Open Sound Control (OSC)" active="0"/>
    <Protocol name="Generic MIDI" active="0"/>
  </ControlProtocols>
</Config>
"""


def test_osc_config_enable_disable(tmp_path, monkeypatch) -> None:
    from toikhoi_kit.daw.ardour import osc_config_status, set_osc_config

    monkeypatch.setattr("toikhoi_kit.daw.ardour.osc.ardour_is_running", lambda: False)
    config = tmp_path / "config"
    config.write_text(CONFIG_XML)
    status = osc_config_status(config)
    assert (status.enabled, status.changed, status.running) == (False, False, False)

    result = set_osc_config(True, config)
    assert result.enabled and result.changed and not result.dry_run
    text = config.read_text()
    assert 'name="Open Sound Control (OSC)" active="1" config=""/>' in text
    assert '<Protocol name="Mackie" active="0"/>' in text
    assert osc_config_status(config).enabled

    unchanged = set_osc_config(True, config)
    assert not unchanged.changed
    disabled = set_osc_config(False, config)
    assert disabled.changed and not osc_config_status(config).enabled
    assert 'name="Open Sound Control (OSC)" active="0" config=""/>' in config.read_text()


def test_osc_config_refuses_while_running(tmp_path, monkeypatch) -> None:
    from toikhoi_kit.daw.ardour import set_osc_config

    monkeypatch.setattr("toikhoi_kit.daw.ardour.osc.ardour_is_running", lambda: True)
    config = tmp_path / "config"
    config.write_text(CONFIG_XML)
    with pytest.raises(RuntimeError):
        set_osc_config(True, config)
    assert config.read_text() == CONFIG_XML
    with pytest.raises(RuntimeError):
        set_osc_config(False, config, force=False, dry_run=False)
    preview = set_osc_config(True, config, dry_run=True)
    assert preview.changed and preview.dry_run and config.read_text() == CONFIG_XML
    assert set_osc_config(True, config, force=True).changed


def test_full_osc_api_shapes() -> None:
    from toikhoi_kit.daw.ardour import list_simple_actions

    fake = FakePythonOscClient()
    client = ArdourOSCClient(client=fake)
    assert "transport_play" in list_simple_actions()
    client.trigger("transport_play")
    client.trigger("toggle_click", 1)
    client.set_transport_speed(1.5)
    client.locate(48000, roll=True)
    client.loop_location(0, 96000)
    client.add_marker("Verse")
    client.add_section("Intro")
    client.rename_marker("Verse", "Chorus")
    client.goto_marker("Chorus")
    client.set_click_level(0.5)
    client.strip(2, "db_delta", -1.5)
    client.set_fader(2, 0.8)
    client.set_pan_width(2, 0.5)
    client.set_strip_name(2, "Vocal")
    client.assign_vca(2, "Vocals", True)
    client.expand_strip(2, True)
    client.plugin_list(2)
    client.plugin_parameter(2, 1, 3, 0.25)
    client.plugin_activate(2, 1)
    client.plugin_deactivate(2, 1)
    client.plugin_reset(2, 1)
    client.plugin_descriptor(2, 1)
    client.plugin_parameter_print(2, 1, 3)
    client.set_send_gain(2, 1, -3.0)
    client.set_send_fader(2, 1, 0.5)
    client.set_send_enable(2, 1, True)
    client.sends(2)
    client.receives(2)
    client.strip_list()
    client.strip_list_legacy()
    client.strip_listen(1, 2)
    client.strip_ignore(2)
    client.set_custom_mode(1.0)
    client.set_master_gain(-6.0)
    client.set_master_fader(0.5)
    client.set_master_mute(True)
    client.set_master_solo(False)
    client.set_monitor_mute(True)
    client.set_monitor_dim(False)
    client.set_monitor_mono(True)
    client.select_expand(True)
    client.select_send_gain(1, -3.0)
    client.select_send_fader(1, 0.5)
    client.select_send_enable(1, True)
    client.select_master_send_enable(True)
    client.select_send_page(1.0)
    client.select_plug_page(1.0)
    client.select_plugin(1.0)
    client.select_plugin_activate(True)
    client.select_plugin_parameter(3, 0.25)
    client.select_plugin_parameter(3, 0.25, plugin_id=2)
    client.select_plugin_parameter_inline(3, 0.25, plugin_id=2)
    client.select_eq("1", "gain", 1.0)
    client.select_eq_hpf(freq=80.0)
    client.select_eq_lpf(enable=1.0)
    client.select_group("mute", True)
    client.select_send_gain_at(1, -3.0)
    client.select_eq_at(1, "freq", 100.0)
    client.select_add_personal_send("Cue")
    client.cue_bus(1)
    client.cue_connect(True)
    client.cue_connect_output("system:playback_1")
    client.cue_new_bus("Foldback", "system:playback_1")
    client.cue_new_send("Vocal")
    client.cue_next_bus()
    client.cue_previous_bus()
    client.cue_send_fader(1, 0.5)
    client.cue_send_enable(1, 1.0)
    client.cue_fader(0.5)
    client.cue_mute(True)
    client.configure_surface(8, 0xFF, 0, 1, 4, 4, port=9000, linkset=1, linkid=2)
    client.set_surface_feedback(0x1F)
    client.set_surface_bank_size(8)
    client.set_surface_gainmode(1)
    client.set_surface_strip_types(0xFF)
    client.set_surface_send_page_size(4)
    client.set_surface_plugin_page_size(4)
    client.set_surface_port(9000)
    client.set_link_bank_size(1, 8)
    client.set_link(1, 2)
    client.trigger_cue_row(1)
    client.trigger_stop_all(1)
    client.trigger_stop(1, 2)
    client.trigger_bang(1, 2)
    client.trigger_unbang(1, 2)
    client.tbank_step_route(1)
    client.tbank_step_row(1)
    client.store_mixer_scene(1)
    client.recall_mixer_scene(1)
    client.use_group(True)
    client.goto_end()
    client.undo()
    client.redo()
    client.scrub(0.5)
    client.jog(0.25)
    client.set_jog_mode(1.0)
    client.jump_bars(2.0)
    client.jump_seconds(3.0)

    sent = dict(fake.sent)
    assert sent["/transport_play"] == []
    assert sent["/toggle_click"] == [1]
    assert sent["/locate"] == [48000, 1]
    assert sent["/loop_location"] == [0, 96000]
    assert sent["/strip/db_delta"] == [2, -1.5]
    assert sent["/strip/plugin/parameter"] == [2, 1, 3, 0.25]
    assert sent["/strip/send/gain"] == [2, 1, -3.0]
    assert sent["/master/gain"] == [-6.0]
    assert sent["/monitor/dim"] == [0]
    assert ("/select/plugin/parameter", [3, 0.25]) in fake.sent
    assert ("/select/plugin/parameter", [2, 3, 0.25]) in fake.sent
    assert sent["/select/eq_gain/1"] == [1.0]
    assert sent["/select/group/mute"] == [1]
    assert sent["/cue/bus"] == [1]
    assert sent["/set_surface"] == [8, 0xFF, 0, 1, 4, 4, 9000, 1, 2]
    assert sent["/link/set"] == [1, 2]

    client2 = ArdourOSCClient(client=fake)
    client2.select_plugin_parameter_inline(3, 0.25, plugin_id=2)
    assert fake.sent[-1] == ("/select/plugin/parameter/2/3", [0.25])
    with pytest.raises(ValueError):
        client2.trigger("not_an_action")
    with pytest.raises(ValueError):
        client2.send("missing-slash")


class FakeReplySocket:
    def __init__(self, packets: list[bytes]) -> None:
        self.packets = list(packets)
        self.timeouts: list[float] = []

    def settimeout(self, value: float) -> None:
        self.timeouts.append(value)

    def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
        if not self.packets:
            raise TimeoutError
        return self.packets.pop(0), ("127.0.0.1", 3819)


def _reply(*args: object) -> bytes:
    from pythonosc.osc_message_builder import OscMessageBuilder

    builder = OscMessageBuilder(address="#reply")
    for arg in args:
        builder.add_arg(arg)
    return builder.build().dgram


def test_query_replies_and_strip_state() -> None:
    fake = FakePythonOscClient()
    sock = FakeReplySocket([_reply("/strip/state", "MT", "Drums", 0, 2, 1, 0)])
    client = ArdourOSCClient(client=fake)
    state = client.query_strip_state(1, sock=sock)
    assert fake.sent == [("/strip/state/#current_value", [0])]
    assert state == {
        "kind": "MT",
        "name": "Drums",
        "inputs": 0,
        "outputs": 2,
        "muted": True,
        "soloed": False,
    }
    assert sock.timeouts
