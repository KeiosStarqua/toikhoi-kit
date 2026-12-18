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
