"""Minimal UDP OSC client for controlling a running Ardour session."""

from __future__ import annotations

import math
import socket
import struct
from typing import Any, Self

DEFAULT_OSC_HOST = "127.0.0.1"
DEFAULT_OSC_PORT = 3819
OscArg = int | float | str | bytes
_OSC_HEADER = struct.Struct(">i")


def _pad4(data: bytes) -> bytes:
    return data + b"\x00" * ((-len(data)) % 4)


def _encode_string(value: str) -> bytes:
    return _pad4(value.encode("utf-8") + b"\x00")


def encode_osc_message(address: str, *args: OscArg) -> bytes:
    """Encode an OSC message with int32, float32, string and blob arguments."""
    if not address.startswith("/"):
        raise ValueError(f"OSC address must start with '/': {address!r}")
    tags = [","]
    payload = bytearray()
    for arg in args:
        if isinstance(arg, bool):
            raise TypeError("bool OSC arguments are not supported; pass 1/0")
        if isinstance(arg, int):
            if not -(2**31) <= arg < 2**31:
                raise ValueError(f"int OSC argument out of range: {arg}")
            tags.append("i")
            payload += _OSC_HEADER.pack(arg)
        elif isinstance(arg, float):
            tags.append("f")
            payload += struct.pack(">f", arg)
        elif isinstance(arg, str):
            tags.append("s")
            payload += _encode_string(arg)
        elif isinstance(arg, (bytes, bytearray)):
            tags.append("b")
            payload += _OSC_HEADER.pack(len(arg))
            payload += _pad4(bytes(arg))
        else:
            raise TypeError(f"unsupported OSC argument type: {type(arg).__name__}")
    return _encode_string(address) + _encode_string("".join(tags)) + bytes(payload)


def _read_string(data: bytes, offset: int) -> tuple[str, int]:
    end = data.find(b"\x00", offset)
    if end < 0:
        raise ValueError("unterminated OSC string")
    value = data[offset:end].decode("utf-8")
    return value, offset + ((end - offset + 4) & ~3)


def decode_osc_message(data: bytes) -> tuple[str, list[OscArg]]:
    """Decode a single OSC message; raise ValueError for malformed packets."""
    address, offset = _read_string(data, 0)
    if not address.startswith("/"):
        raise ValueError("invalid OSC address")
    tags, offset = _read_string(data, offset)
    if not tags.startswith(","):
        raise ValueError("missing OSC type tag string")
    args: list[OscArg] = []
    for tag in tags[1:]:
        if tag == "i":
            if offset + 4 > len(data):
                raise ValueError("truncated OSC int argument")
            args.append(_OSC_HEADER.unpack_from(data, offset)[0])
            offset += 4
        elif tag == "f":
            if offset + 4 > len(data):
                raise ValueError("truncated OSC float argument")
            args.append(struct.unpack_from(">f", data, offset)[0])
            offset += 4
        elif tag == "s":
            value, offset = _read_string(data, offset)
            args.append(value)
        elif tag == "b":
            if offset + 4 > len(data):
                raise ValueError("truncated OSC blob size")
            size = _OSC_HEADER.unpack_from(data, offset)[0]
            offset += 4
            end = offset + ((size + 3) & ~3)
            if size < 0 or end > len(data):
                raise ValueError("truncated OSC blob argument")
            args.append(data[offset : offset + size])
            offset = end
        else:
            raise ValueError(f"unsupported OSC type tag: {tag!r}")
    return address, args


def _strip_id(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"OSC strip id must be a positive int: {value!r}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite: {value!r}")
    return value


class ArdourOSCClient:
    """Send transport and strip commands to a running Ardour via UDP OSC.

    Ardour must have the Open Sound Control surface enabled (Edit > Preferences >
    Control Surfaces > OSC, default port 3819). Strip ids are OSC strip identifiers,
    not session route UUIDs.
    """

    def __init__(
        self,
        host: str = DEFAULT_OSC_HOST,
        port: int = DEFAULT_OSC_PORT,
        *,
        sock: Any | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._owns_socket = sock is None
        self._socket = (
            sock if sock is not None else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        )

    def close(self) -> None:
        if self._owns_socket:
            self._socket.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def send(self, address: str, *args: OscArg) -> None:
        """Send one OSC message to the configured host and port."""
        self._socket.sendto(encode_osc_message(address, *args), (self.host, self.port))

    def play(self) -> None:
        self.send("/transport_play")

    def stop(self) -> None:
        self.send("/transport_stop")

    def save(self) -> None:
        self.send("/save_state")

    def goto_start(self) -> None:
        self.send("/goto_start")

    def set_gain(self, strip_id: int, gain_db: float) -> None:
        self.send("/strip/gain", _strip_id(strip_id), _finite("gain_db", gain_db))

    def set_mute(self, strip_id: int, enabled: bool) -> None:
        self.send("/strip/mute", _strip_id(strip_id), int(bool(enabled)))

    def set_solo(self, strip_id: int, enabled: bool) -> None:
        self.send("/strip/solo", _strip_id(strip_id), int(bool(enabled)))

    def set_pan(self, strip_id: int, position: float) -> None:
        self.send(
            "/strip/pan_stereo_position",
            _strip_id(strip_id),
            _finite("position", position),
        )

    def action(self, name: str) -> None:
        if not name:
            raise ValueError("action name must not be empty")
        self.send("/access_action", name)
