"""Slip Sound MCP client, connection discovery, installer and CLI tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.samples.slip_sound import (
    SlipSoundClient,
    SlipSoundConnection,
    SlipSoundConnectionError,
    SlipSoundError,
    connection_candidates,
    default_opencode_config,
    install_opencode_mcp,
    load_connection,
)

runner = CliRunner()


def _sound() -> dict[str, Any]:
    return {
        "filename": "kick.wav",
        "path": "/lib/kick.wav",
        "duration": 0.5,
        "channels": 2,
        "sample_rate": 48000,
        "category": "Drums",
        "subcategory": "Kick",
        "favorite": False,
    }


class FakeSlipSound:
    def __init__(self, style: str = "electron") -> None:
        self.style = style
        self.calls: list[tuple[str, Any, dict[str, str]]] = []
        self.tool_calls: list[tuple[str, dict[str, Any]]] = []
        self.deleted = False

    def tools(self) -> list[dict[str, Any]]:
        if self.style == "electron":
            return [
                {
                    "name": "search_sounds",
                    "inputSchema": {
                        "properties": {
                            "query": {},
                            "category": {},
                            "subcategory": {},
                            "folder": {},
                            "channels": {},
                            "maxDuration": {},
                            "favoriteOnly": {},
                            "limit": {},
                            "offset": {},
                        }
                    },
                },
                {
                    "name": "list_uncategorized_sounds",
                    "inputSchema": {"properties": {"page": {}, "pageSize": {}}},
                },
                {
                    "name": "export_sound",
                    "inputSchema": {
                        "properties": {
                            "sourcePath": {},
                            "destPath": {},
                            "format": {},
                            "sampleRate": {},
                            "bitDepth": {},
                            "oggQuality": {},
                            "start": {},
                            "end": {},
                            "processing": {},
                        }
                    },
                },
                {"name": "get_sound", "inputSchema": {"properties": {"path": {}}}},
                {
                    "name": "set_category",
                    "inputSchema": {"properties": {"path": {}, "category": {}, "subcategory": {}}},
                },
                {"name": "get_library_status", "inputSchema": {"properties": {}}},
                {"name": "toggle_favorite", "inputSchema": {"properties": {"path": {}}}},
            ]
        return [
            {
                "name": "search_sounds",
                "inputSchema": {
                    "properties": {
                        "filename": {},
                        "category": {},
                        "subcategory": {},
                        "folder": {},
                        "channels": {},
                        "min_duration": {},
                        "max_duration": {},
                        "favorite": {},
                        "limit": {},
                        "offset": {},
                    }
                },
            },
            {
                "name": "list_uncategorized_sounds",
                "inputSchema": {"properties": {"limit": {}, "offset": {}}},
            },
            {
                "name": "export_sound",
                "inputSchema": {
                    "properties": {
                        "path": {},
                        "output": {},
                        "start": {},
                        "end": {},
                        "format": {},
                        "sample_rate": {},
                        "effects": {},
                    }
                },
            },
            {"name": "get_sound", "inputSchema": {"properties": {"path": {}}}},
            {
                "name": "set_category",
                "inputSchema": {"properties": {"path": {}, "category": {}, "subcategory": {}}},
            },
            {"name": "get_library_status", "inputSchema": {"properties": {}}},
        ]

    def _tool_result(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        sound = _sound()

        def ok(payload: Any) -> dict[str, Any]:
            text = payload if isinstance(payload, str) else json.dumps(payload)
            return {"content": [{"type": "text", "text": text}], "isError": False}

        if name == "search_sounds":
            if self.style == "electron":
                return ok({"total": 1, "results": [sound]})
            return ok({"total": 1, "limit": 50, "offset": 0, "sounds": [sound]})
        if name == "list_uncategorized_sounds":
            if self.style == "electron":
                return ok(
                    {
                        "page": args.get("page", 1),
                        "pageSize": args.get("pageSize", 25),
                        "total": 1,
                        "totalPages": 1,
                        "results": [sound],
                    }
                )
            return ok(
                {
                    "total": 1,
                    "limit": args.get("limit"),
                    "offset": args.get("offset"),
                    "sounds": [sound],
                }
            )
        if name == "get_library_status":
            if self.style == "electron":
                return ok({"folder": "/lib", "count": 3})
            return ok({"library": "/lib", "sound_count": 3, "scanning": False})
        if name == "get_sound":
            if args.get("path") != "/lib/kick.wav":
                return {
                    "content": [{"type": "text", "text": f"No sound found at {args.get('path')}"}],
                    "isError": True,
                }
            return ok({"sound": sound} if self.style == "rune" else sound)
        if name == "set_category":
            if self.style == "electron":
                return ok(
                    {
                        "path": args["path"],
                        "category": args["category"],
                        "subcategory": args.get("subcategory"),
                    }
                )
            return ok({"ok": True, "sound": sound})
        if name == "toggle_favorite":
            return ok({"path": args["path"], "favorite": True})
        if name == "export_sound":
            if self.style == "electron":
                return ok({"destPath": args["destPath"]})
            return ok({"ok": True, "path": args["output"]})
        return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            self.deleted = True
            return httpx.Response(200)
        body = json.loads(request.content or b"{}")
        method = body.get("method")
        headers = {key.lower(): value for key, value in request.headers.items()}
        self.calls.append((str(method), body.get("params"), headers))
        if method == "initialize":
            response_headers = {"mcp-session-id": "sess-1"} if self.style == "electron" else {}
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "slip-sound", "version": "1.0"},
                    },
                },
                headers=response_headers,
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": self.tools()}},
            )
        if method == "tools/call":
            params = body.get("params", {})
            name = params.get("name")
            args = params.get("arguments", {})
            self.tool_calls.append((name, args))
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": body["id"], "result": self._tool_result(name, args)},
            )
        return httpx.Response(400, json={"error": {"message": "bad request"}})


def _connection() -> SlipSoundConnection:
    return SlipSoundConnection(
        url="http://127.0.0.1:39457/mcp", token="secret-token", source=Path("/x/conn.json")
    )


def _client(fake: FakeSlipSound) -> SlipSoundClient:
    return SlipSoundClient(_connection(), transport=httpx.MockTransport(fake.handle))


def test_electron_client_adapts_args_and_uses_session():
    fake = FakeSlipSound("electron")
    client = _client(fake)
    client.initialize()
    assert fake.calls[0][2].get("authorization") == "Bearer secret-token"
    assert "mcp-session-id" not in fake.calls[0][2]
    assert fake.calls[-1][2].get("mcp-session-id") == "sess-1"

    payload = client.search(
        "kick", favorite=True, max_duration=2.0, category="Drums", limit=10, offset=5
    )
    assert payload["total"] == 1
    _, args = fake.tool_calls[-1]
    assert args == {
        "query": "kick",
        "category": "Drums",
        "limit": 10,
        "offset": 5,
        "favoriteOnly": True,
        "maxDuration": 2.0,
    }
    assert fake.calls[-1][2].get("mcp-session-id") == "sess-1"

    with pytest.raises(SlipSoundError, match="min-duration"):
        client.search("kick", min_duration=0.1)

    client.list_uncategorized(page=2, page_size=10)
    assert fake.tool_calls[-1][1] == {"page": 2, "pageSize": 10}

    sound = client.get_sound("/lib/kick.wav")
    assert sound["filename"] == "kick.wav"

    client.export_sound(
        "/lib/kick.wav",
        Path("/out/kick.wav"),
        sample_rate=48000,
        bit_depth=24,
        start=0.1,
        processing={"mono": True},
    )
    assert fake.tool_calls[-1][1] == {
        "sourcePath": "/lib/kick.wav",
        "destPath": "/out/kick.wav",
        "format": "wav",
        "sampleRate": 48000,
        "bitDepth": "24",
        "start": 0.1,
        "processing": {"mono": True},
    }

    with pytest.raises(SlipSoundError, match="No sound found"):
        client.get_sound("/missing.wav")

    client.close()
    assert fake.deleted


def test_rune_client_adapts_args_without_session():
    fake = FakeSlipSound("rune")
    client = _client(fake)
    payload = client.search(
        "kick", favorite=True, min_duration=0.1, max_duration=2.0, limit=10, offset=5
    )
    assert payload["sounds"][0]["filename"] == "kick.wav"
    args = fake.tool_calls[-1][1]
    assert args == {
        "filename": "kick",
        "limit": 10,
        "offset": 5,
        "favorite": True,
        "min_duration": 0.1,
        "max_duration": 2.0,
    }
    assert "mcp-session-id" not in fake.calls[-1][2]

    client.list_uncategorized(page=2, page_size=10)
    assert fake.tool_calls[-1][1] == {"limit": 10, "offset": 10}

    sound = client.get_sound("/lib/kick.wav")
    assert sound["filename"] == "kick.wav"

    client.export_sound(
        "/lib/kick.wav", Path("/out/kick.wav"), sample_rate=48000, bit_depth=24, end=1.0
    )
    assert fake.tool_calls[-1][1] == {
        "path": "/lib/kick.wav",
        "output": "/out/kick.wav",
        "format": "wav24",
        "sample_rate": 48000,
        "end": 1.0,
    }
    client.close()
    assert not fake.deleted


def test_connection_discovery_and_parsing(tmp_path, monkeypatch):
    monkeypatch.delenv("SLIP_SOUND_MCP_CONNECTION", raising=False)
    monkeypatch.delenv("SLIP_SOUND_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config_dir = tmp_path / "Slip Sound"
    config_dir.mkdir()
    conn_path = config_dir / "mcp-connection.json"
    conn_path.write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:39457/mcp",
                "token": "tok-123",
                "mcpServersEntry": {
                    "slip-sound": {
                        "type": "http",
                        "url": "ignored",
                        "headers": {"Authorization": "Bearer nested"},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    paths = connection_candidates()
    assert conn_path in paths
    connection = load_connection(conn_path)
    assert connection.url == "http://127.0.0.1:39457/mcp"
    assert connection.token == "tok-123"
    assert "tok-123" not in repr(connection)
    assert connection.opencode_entry(timeout_ms=60000) == {
        "type": "remote",
        "url": "http://127.0.0.1:39457/mcp",
        "headers": {"Authorization": "Bearer tok-123"},
        "timeout": 60000,
    }

    nested = tmp_path / "nested.json"
    nested.write_text(
        json.dumps(
            {
                "mcpServersEntry": {
                    "slip-sound": {
                        "type": "http",
                        "url": "http://127.0.0.1:40000/mcp",
                        "headers": {"Authorization": "Bearer nested-token"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    parsed = load_connection(nested)
    assert parsed.url == "http://127.0.0.1:40000/mcp"
    assert parsed.token == "nested-token"

    monkeypatch.setenv("SLIP_SOUND_MCP_CONNECTION", str(nested))
    assert connection_candidates() == [nested]

    with pytest.raises(SlipSoundConnectionError):
        load_connection(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(SlipSoundConnectionError):
        load_connection(bad)


def test_install_opencode_mcp_merges_and_preserves(tmp_path):
    project = tmp_path / "project"
    config = project / ".opencode" / "opencode.json"
    config.parent.mkdir(parents=True)
    original = {
        "model": "example/model",
        "mcp": {"servers": {"other": {"type": "remote", "url": "http://example/mcp"}}},
    }
    config.write_text(json.dumps(original), encoding="utf-8")

    preview = install_opencode_mcp(_connection(), project_dir=project, dry_run=True)
    assert preview["changed"] is True
    assert preview["config_path"] == str(config)
    assert json.loads(config.read_text(encoding="utf-8")) == original
    assert "secret-token" not in json.dumps(preview)

    result = install_opencode_mcp(_connection(), project_dir=project)
    assert result["changed"] is True
    stored = json.loads(config.read_text(encoding="utf-8"))
    assert stored["model"] == "example/model"
    assert stored["mcp"]["servers"]["other"] == original["mcp"]["servers"]["other"]
    assert stored["mcp"]["servers"]["slip-sound"] == {
        "type": "remote",
        "url": "http://127.0.0.1:39457/mcp",
        "headers": {"Authorization": "Bearer secret-token"},
        "timeout": 120000,
    }

    again = install_opencode_mcp(_connection(), project_dir=project)
    assert again["changed"] is False
    assert "secret-token" not in json.dumps(again)


def test_default_opencode_config_prefers_existing_jsonc(tmp_path):
    assert default_opencode_config(tmp_path) == tmp_path / ".opencode" / "opencode.json"
    jsonc = tmp_path / ".opencode" / "opencode.jsonc"
    jsonc.parent.mkdir()
    jsonc.write_text("{}", encoding="utf-8")
    assert default_opencode_config(tmp_path) == jsonc


def test_install_gitignores_token_config_in_git_repo(tmp_path):
    project = tmp_path / "repo"
    (project / ".git").mkdir(parents=True)
    result = install_opencode_mcp(_connection(), project_dir=project)
    assert result["gitignore"] == {
        "path": str(project / ".gitignore"),
        "entry": ".opencode/opencode.json",
        "updated": True,
    }
    assert (project / ".gitignore").read_text(encoding="utf-8") == ".opencode/opencode.json\n"

    again = install_opencode_mcp(_connection(), project_dir=project)
    assert again["gitignore"]["updated"] is False
    assert (project / ".gitignore").read_text(encoding="utf-8") == ".opencode/opencode.json\n"

    project2 = tmp_path / "repo2"
    (project2 / ".git").mkdir(parents=True)
    (project2 / ".gitignore").write_text(".opencode/\n", encoding="utf-8")
    preview = install_opencode_mcp(_connection(), project_dir=project2, dry_run=True)
    assert preview["gitignore"]["updated"] is False
    assert not (project2 / ".opencode").exists()


def test_cli_slip_sound_commands_and_install(tmp_path, monkeypatch):
    fake = FakeSlipSound("electron")
    monkeypatch.setattr(
        SlipSoundClient,
        "connect",
        classmethod(
            lambda cls, connection=None, *, timeout=120.0: SlipSoundClient(
                _connection(), transport=httpx.MockTransport(fake.handle)
            )
        ),
    )

    result = runner.invoke(app, ["slip-sound", "status", "--json"])
    assert result.exit_code == 0, result.output
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "slip-sound status"
    assert envelope["data"]["library"] == {"folder": "/lib", "count": 3}

    result = runner.invoke(app, ["slip-sound", "search", "kick", "--favorite", "--json"])
    assert result.exit_code == 0, result.output
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "slip-sound search"
    assert envelope["data"]["total"] == 1
    assert fake.tool_calls[-1][1] == {
        "query": "kick",
        "limit": 50,
        "offset": 0,
        "favoriteOnly": True,
    }

    result = runner.invoke(
        app,
        ["slip-sound", "search", "kick", "--format", "text"],
    )
    assert result.exit_code == 0
    assert "kick.wav" in result.stdout and "1 sound(s)" in result.stdout

    result = runner.invoke(
        app,
        [
            "slip-sound",
            "set-category",
            "/lib/kick.wav",
            "Drums",
            "--subcategory",
            "Kick",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert fake.tool_calls[-1][1] == {
        "path": "/lib/kick.wav",
        "category": "Drums",
        "subcategory": "Kick",
    }

    result = runner.invoke(app, ["slip-sound", "get", "/missing.wav", "--json"])
    assert result.exit_code == 5
    assert "No sound found" in result.output

    out = tmp_path / "exported.wav"
    result = runner.invoke(
        app,
        [
            "slip-sound",
            "export",
            "/lib/kick.wav",
            "-o",
            str(out),
            "--sample-rate",
            "48000",
            "--gain-db",
            "-3",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["out"] == str(out)
    assert fake.tool_calls[-1][1]["processing"] == {"gainMode": "gain", "gainDb": -3.0}

    result = runner.invoke(
        app,
        [
            "slip-sound",
            "export",
            "/lib/kick.wav",
            "-o",
            str(out),
            "--gain-db",
            "-3",
            "--normalize-lufs",
            "-14",
        ],
    )
    assert result.exit_code == 2
    assert "use only one" in result.output

    project = tmp_path / "project"
    result = runner.invoke(
        app,
        [
            "slip-sound",
            "install",
            "--project-dir",
            str(project),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    config_path = project / ".opencode" / "opencode.json"
    stored = json.loads(config_path.read_text(encoding="utf-8"))
    assert stored["mcp"]["servers"]["slip-sound"]["headers"]["Authorization"] == (
        "Bearer secret-token"
    )
    assert json.loads(result.stdout)["data"]["changed"] is True
    assert "secret-token" not in result.stdout


def test_cli_slip_sound_missing_connection_exit_code(monkeypatch):
    def fail_connect(cls, connection=None, *, timeout=120.0):
        raise SlipSoundConnectionError("no Slip Sound mcp-connection.json found")

    monkeypatch.setattr(SlipSoundClient, "connect", classmethod(fail_connect))
    result = runner.invoke(app, ["slip-sound", "status", "--json"])
    assert result.exit_code == 6
    assert "no Slip Sound" in result.output
