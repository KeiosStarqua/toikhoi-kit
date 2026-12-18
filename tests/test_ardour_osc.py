"""Ardour OSC encoding and client command tests (no real sockets)."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.daw.ardour import (
    ArdourOSCClient,
    decode_osc_message,
    encode_osc_message,
)


def test_osc_roundtrip() -> None:
    packet = encode_osc_message("/strip/gain", 1, -6.0, "Vocal", b"\x01\x02\x03")
    address, args = decode_osc_message(packet)
    assert address == "/strip/gain"
    assert args[0] == 1
    assert args[1] == pytest.approx(-6.0, abs=1e-5)
    assert args[2] == "Vocal"
    assert args[3] == b"\x01\x02\x03"
    assert len(packet) % 4 == 0


def test_osc_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        encode_osc_message("no-slash")
    with pytest.raises(TypeError):
        encode_osc_message("/x", True)
    with pytest.raises(ValueError):
        decode_osc_message(b"garbage")


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[tuple[bytes, tuple[str, int]]] = []

    def sendto(self, packet: bytes, addr: tuple[str, int]) -> int:
        self.sent.append((packet, addr))
        return len(packet)

    def close(self) -> None:  # pragma: no cover - not owned by client
        raise AssertionError("client must not close an injected socket")


def test_client_sends_expected_messages() -> None:
    sock = FakeSocket()
    client = ArdourOSCClient("10.0.0.2", 9999, sock=sock)
    client.play()
    client.stop()
    client.save()
    client.goto_start()
    client.set_gain(2, -6.0)
    client.set_mute(2, True)
    client.set_solo(3, False)
    client.set_pan(4, 0.25)
    client.action("Save")

    decoded = [decode_osc_message(packet) for packet, _ in sock.sent]
    assert all(addr == ("10.0.0.2", 9999) for _, addr in sock.sent)
    assert decoded[0] == ("/transport_play", [])
    assert decoded[1] == ("/transport_stop", [])
    assert decoded[2] == ("/save_state", [])
    assert decoded[3] == ("/goto_start", [])
    assert decoded[4][0] == "/strip/gain"
    assert decoded[4][1][0] == 2
    assert decoded[4][1][1] == pytest.approx(-6.0)
    assert decoded[5] == ("/strip/mute", [2, 1])
    assert decoded[6] == ("/strip/solo", [3, 0])
    assert decoded[7][0] == "/strip/pan_stereo_position"
    assert decoded[7][1][1] == pytest.approx(0.25)
    assert decoded[8] == ("/access_action", ["Save"])
    client.close()


def test_client_validates_arguments() -> None:
    sock = FakeSocket()
    client = ArdourOSCClient(sock=sock)
    with pytest.raises(ValueError):
        client.set_gain(0, -3.0)
    with pytest.raises(ValueError):
        client.set_gain(1, float("nan"))
    with pytest.raises(ValueError):
        client.action("")
    assert sock.sent == []


def test_cli_osc_gain(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int, tuple[object, ...]]] = []

    class StubClient:
        def __init__(self, host: str, port: int) -> None:
            self.target = (host, port)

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
        ],
    )
    assert result.exit_code == 0, result.output
    assert calls == [("set_gain", 2, (-6.0,))]
    payload = json.loads(result.output)
    assert payload["data"]["address"] == "/strip/gain"
    assert payload["data"]["port"] == 3820
