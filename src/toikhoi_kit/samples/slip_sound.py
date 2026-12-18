"""Slip Sound MCP client and OpenCode MCP installer.

Slip Sound (Electron and the Rune fork) exposes its local sample library over a loopback
MCP HTTP server. The server mints a bearer token per launch and writes ``mcp-connection.json``
to the app config directory; this module reads that file at runtime instead of storing tokens.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

import httpx

from .. import __version__

_PROTOCOL_VERSION = "2024-11-05"
_ELECTRON_CONFIG_DIR = "Slip Sound"
_RUNE_CONFIG_DIR = "slip-sound-rune"
_DEFAULT_TIMEOUT_MS = 120_000


class SlipSoundError(RuntimeError):
    """Slip Sound MCP or configuration failure."""


class SlipSoundConnectionError(SlipSoundError):
    """No usable Slip Sound MCP connection file was found."""


@dataclass(frozen=True)
class SlipSoundConnection:
    """Connection details read from Slip Sound's ``mcp-connection.json``."""

    url: str
    token: str = field(repr=False)
    source: Path | None = None

    @property
    def authorization(self) -> str:
        return f"Bearer {self.token}"

    def opencode_entry(self, *, timeout_ms: int = _DEFAULT_TIMEOUT_MS) -> dict[str, Any]:
        """Return the OpenCode ``mcp.servers.<name>`` entry for this connection."""
        return {
            "type": "remote",
            "url": self.url,
            "headers": {"Authorization": self.authorization},
            "timeout": int(timeout_ms),
        }


def _config_dirs() -> list[Path]:
    dirs: list[Path] = []
    rune_dir = os.environ.get("SLIP_SOUND_CONFIG_DIR")
    if rune_dir:
        dirs.append(Path(rune_dir).expanduser())
    home = Path.home()
    if sys.platform == "darwin":
        dirs.append(home / "Library" / "Application Support")
    elif os.name == "nt" and (appdata := os.environ.get("APPDATA")):
        dirs.append(Path(appdata))
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        dirs.append(Path(xdg).expanduser() if xdg else home / ".config")
    unique: list[Path] = []
    for directory in dirs:
        if directory not in unique:
            unique.append(directory)
    return unique


def connection_candidates(explicit: str | Path | None = None) -> list[Path]:
    """Return existing ``mcp-connection.json`` paths in discovery order."""
    chosen = explicit if explicit is not None else os.environ.get("SLIP_SOUND_MCP_CONNECTION")
    if chosen:
        path = Path(chosen).expanduser()
        return [path] if path.is_file() else []
    candidates: list[Path] = []
    for directory in _config_dirs():
        direct = directory / "mcp-connection.json"
        if (
            os.environ.get("SLIP_SOUND_CONFIG_DIR")
            and directory == Path(os.environ["SLIP_SOUND_CONFIG_DIR"]).expanduser()
        ):
            candidates.append(direct)
        candidates.append(directory / _RUNE_CONFIG_DIR / "mcp-connection.json")
        candidates.append(directory / _ELECTRON_CONFIG_DIR / "mcp-connection.json")
    found: list[Path] = []
    for path in candidates:
        if path.is_file() and path not in found:
            found.append(path)
    return found


def _extract_entry(data: Mapping[str, Any]) -> tuple[str | None, str | None]:
    for key in ("mcpServersEntry", "mcpServers"):
        block = data.get(key)
        if not isinstance(block, Mapping):
            continue
        entry = block.get("slip-sound")
        if not isinstance(entry, Mapping) and block:
            entry = next(iter(block.values()), None)
        if not isinstance(entry, Mapping):
            continue
        url = entry.get("url")
        headers = entry.get("headers")
        auth = headers.get("Authorization") if isinstance(headers, Mapping) else None
        token = None
        if isinstance(auth, str) and auth.lower().startswith("bearer "):
            token = auth.split(" ", 1)[1].strip()
        if isinstance(url, str) and token:
            return url, token
    return None, None


def load_connection(path: str | Path) -> SlipSoundConnection:
    """Load connection URL and bearer token from one ``mcp-connection.json``."""
    target = Path(path).expanduser()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SlipSoundConnectionError(f"Slip Sound connection file not found: {target}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise SlipSoundConnectionError(
            f"invalid Slip Sound connection file {target}: {exc}"
        ) from exc
    if not isinstance(raw, Mapping):
        raise SlipSoundConnectionError(
            f"invalid Slip Sound connection file {target}: not an object"
        )
    url = raw.get("url")
    token = raw.get("token")
    if not (isinstance(url, str) and url and isinstance(token, str) and token):
        url, token = _extract_entry(raw)
    if not (isinstance(url, str) and url and isinstance(token, str) and token):
        raise SlipSoundConnectionError(
            f"invalid Slip Sound connection file {target}: missing url or bearer token"
        )
    return SlipSoundConnection(url=url, token=token, source=target)


def _response_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip()[:200] or response.reason_phrase
    if isinstance(payload, Mapping):
        error = payload.get("error")
        if isinstance(error, Mapping) and error.get("message"):
            return str(error["message"])
        if payload.get("message"):
            return str(payload["message"])
    return str(payload)[:200]


def _decode_sse(text: str, request_id: int) -> dict[str, Any]:
    messages: list[Any] = []
    data_lines: list[str] = []

    def flush() -> None:
        if not data_lines:
            return
        raw = "\n".join(data_lines)
        data_lines.clear()
        try:
            messages.append(json.loads(raw))
        except json.JSONDecodeError:
            return

    for line in text.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif not line.strip():
            flush()
    flush()
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("id") == request_id:
            return message
    raise SlipSoundError("Slip Sound MCP returned no response for the request")


def _decode_tool_result(result: Any, tool: str) -> Any:
    if not isinstance(result, Mapping):
        return result
    content = result.get("content")
    texts: list[str] = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, Mapping) and item.get("type") == "text":
                texts.append(str(item.get("text", "")))
    text = "\n".join(part for part in texts if part)
    if result.get("isError"):
        raise SlipSoundError(text or f"Slip Sound tool {tool} failed")
    if not text:
        return result
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


class SlipSoundClient:
    """HTTP JSON-RPC client for Slip Sound's MCP server.

    Both the Electron app (Streamable HTTP with sessions) and the Rune fork (stateless JSON-RPC)
    are supported; tool arguments are mapped using the server's advertised ``tools/list``
    schemas where their field names differ.
    """

    def __init__(
        self,
        connection: SlipSoundConnection,
        *,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.connection = connection
        self._session_id: str | None = None
        self._initialized = False
        self._request_id = 0
        self._tools: dict[str, dict[str, Any]] = {}
        self._timeout = httpx.Timeout(timeout, connect=3.0)
        self._http = httpx.Client(timeout=self._timeout, transport=transport)

    @classmethod
    def connect(
        cls,
        connection: SlipSoundConnection | str | Path | None = None,
        *,
        timeout: float = 120.0,
    ) -> SlipSoundClient:
        """Open the first working connection from ``mcp-connection.json`` candidates."""
        if isinstance(connection, SlipSoundConnection):
            client = cls(connection, timeout=timeout)
            client.initialize()
            return client
        explicit = connection if connection is not None else None
        paths = connection_candidates(explicit)
        if not paths:
            where = f" at {explicit}" if explicit is not None else ""
            raise SlipSoundConnectionError(
                f"no Slip Sound mcp-connection.json found{where}; start Slip Sound and enable "
                "its MCP server in Settings"
            )
        errors: list[str] = []
        for path in paths:
            try:
                info = load_connection(path)
            except SlipSoundConnectionError as exc:
                errors.append(str(exc))
                continue
            client = cls(info, timeout=timeout)
            try:
                client.initialize()
                return client
            except SlipSoundError as exc:
                client.close()
                errors.append(f"{path}: {exc}")
        raise SlipSoundError("could not connect to Slip Sound MCP: " + "; ".join(errors))

    def __enter__(self) -> Self:
        if not self._initialized:
            self.initialize()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._session_id:
            try:
                self._http.delete(self.connection.url, headers=self._headers())
            except httpx.HTTPError:
                pass
            self._session_id = None
        self._http.close()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": self.connection.authorization,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
            headers["MCP-Protocol-Version"] = _PROTOCOL_VERSION
        return headers

    def _post(
        self,
        payload: dict[str, Any],
        *,
        timeout: httpx.Timeout | float | None = None,
    ) -> httpx.Response:
        try:
            response = self._http.post(
                self.connection.url,
                headers=self._headers(),
                json=payload,
                timeout=timeout if timeout is not None else self._timeout,
            )
        except httpx.HTTPError as exc:
            raise SlipSoundError(
                f"cannot reach Slip Sound MCP at {self.connection.url}: {exc}"
            ) from exc
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session_id = session_id
        if response.status_code == 401:
            raise SlipSoundError(
                "Slip Sound MCP rejected the bearer token; start Slip Sound with MCP enabled "
                "and re-run `tk slip-sound install`"
            )
        if response.status_code >= 400:
            raise SlipSoundError(
                f"Slip Sound MCP HTTP {response.status_code}: {_response_detail(response)}"
            )
        return response

    def _rpc(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        timeout: float | None = None,
    ) -> Any:
        self._request_id += 1
        request_id = self._request_id
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": dict(params),
        }
        response = self._post(payload, timeout=timeout)
        if not response.content:
            return {}
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            data = _decode_sse(response.text, request_id)
        else:
            try:
                data = response.json()
            except ValueError as exc:
                raise SlipSoundError(f"Slip Sound MCP returned invalid JSON for {method}") from exc
        if not isinstance(data, dict):
            raise SlipSoundError(f"Slip Sound MCP returned an invalid response for {method}")
        error = data.get("error")
        if isinstance(error, Mapping):
            message = error.get("message") or str(error)
            raise SlipSoundError(f"Slip Sound MCP {method} failed: {message}")
        return data.get("result", {})

    def initialize(self) -> dict[str, Any]:
        """Initialize the MCP session (capturing any session id) and list tools."""
        if self._initialized:
            return {}
        result = self._rpc(
            "initialize",
            {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "toikhoi-kit", "version": __version__},
            },
            timeout=15.0,
        )
        self._post(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            timeout=15.0,
        )
        listed = self._rpc("tools/list", {}, timeout=15.0)
        tools = listed.get("tools") if isinstance(listed, Mapping) else None
        self._tools = {}
        if isinstance(tools, list):
            for tool in tools:
                if isinstance(tool, Mapping) and isinstance(tool.get("name"), str):
                    self._tools[tool["name"]] = dict(tool)
        self._initialized = True
        return result if isinstance(result, dict) else {}

    @property
    def tools(self) -> dict[str, dict[str, Any]]:
        if not self._initialized:
            self.initialize()
        return dict(self._tools)

    def _properties(self, tool: str) -> set[str] | None:
        if not self._initialized:
            self.initialize()
        definition = self._tools.get(tool)
        if not isinstance(definition, Mapping):
            return None
        schema = definition.get("inputSchema")
        if isinstance(schema, Mapping) and isinstance(schema.get("properties"), Mapping):
            return {str(key) for key in schema["properties"]}
        return None

    def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        """Call one MCP tool and return its parsed JSON (or text) payload."""
        if not self._initialized:
            self.initialize()
        result = self._rpc(
            "tools/call",
            {"name": name, "arguments": dict(arguments or {})},
            timeout=timeout,
        )
        return _decode_tool_result(result, name)

    # Typed helpers for the Slip Sound tool set -------------------------------------------
    def get_library_status(self) -> Any:
        return self.call_tool("get_library_status")

    def get_recent_libraries(self) -> Any:
        return self.call_tool("get_recent_libraries")

    def open_library(self, folder: str | Path) -> Any:
        props = self._properties("open_library")
        key = "folderPath" if props is None or "folderPath" in props else "folder"
        return self.call_tool("open_library", {key: str(folder)})

    def reindex_library(self) -> Any:
        return self.call_tool("reindex_library", timeout=300.0)

    def get_categories(self) -> Any:
        return self.call_tool("get_categories")

    def search(
        self,
        query: str = "",
        *,
        category: str | None = None,
        subcategory: str | None = None,
        folder: str | None = None,
        channels: int | None = None,
        min_duration: float | None = None,
        max_duration: float | None = None,
        favorite: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Any:
        props = self._properties("search_sounds")
        args: dict[str, Any] = {}
        if query:
            query_key = "filename" if props is not None and "filename" in props else "query"
            args[query_key] = query
        for key, value in (
            ("category", category),
            ("subcategory", subcategory),
            ("folder", folder),
            ("channels", channels),
            ("limit", limit),
            ("offset", offset),
        ):
            if value is not None:
                args[key] = value
        if favorite is not None:
            fav_key = "favorite" if props is not None and "favorite" in props else "favoriteOnly"
            args[fav_key] = favorite
        if min_duration is not None:
            if props is not None and "min_duration" not in props:
                raise SlipSoundError(
                    "this Slip Sound server does not support the min-duration filter "
                    "(it is only implemented by the Rune edition)"
                )
            args["min_duration"] = min_duration
        if max_duration is not None:
            max_key = (
                "max_duration" if props is not None and "max_duration" in props else "maxDuration"
            )
            args[max_key] = max_duration
        return self.call_tool("search_sounds", args)

    def list_uncategorized(self, *, page: int = 1, page_size: int = 25) -> Any:
        props = self._properties("list_uncategorized_sounds")
        if props is None or "page" in props:
            args = {"page": page, "pageSize": page_size}
        else:
            args = {"limit": page_size, "offset": (page - 1) * page_size}
        return self.call_tool("list_uncategorized_sounds", args)

    def get_sound(self, path: str | Path) -> Any:
        payload = self.call_tool("get_sound", {"path": str(path)})
        if isinstance(payload, Mapping) and "sound" in payload:
            return payload["sound"]
        return payload

    def set_category(
        self,
        path: str | Path,
        category: str,
        subcategory: str | None = None,
    ) -> Any:
        args: dict[str, Any] = {"path": str(path), "category": category}
        if subcategory is not None:
            args["subcategory"] = subcategory
        return self.call_tool("set_category", args)

    def clear_category(self, path: str | Path) -> Any:
        return self.call_tool("clear_category", {"path": str(path)})

    def toggle_favorite(self, path: str | Path) -> Any:
        return self.call_tool("toggle_favorite", {"path": str(path)})

    def reveal_in_folder(self, path: str | Path) -> Any:
        return self.call_tool("reveal_in_folder", {"path": str(path)})

    def export_sound(
        self,
        path: str | Path,
        dest: str | Path,
        *,
        format: str | None = None,
        sample_rate: int | None = None,
        bit_depth: int | None = None,
        ogg_quality: float | None = None,
        start: float | None = None,
        end: float | None = None,
        processing: Mapping[str, Any] | None = None,
    ) -> Any:
        props = self._properties("export_sound")
        dest_str = str(dest)
        fmt = (format or Path(dest_str).suffix.lstrip(".") or "wav").lower()
        if fmt not in ("wav", "ogg"):
            raise SlipSoundError("export format must be wav or ogg")
        if props is None or "sourcePath" in props:
            args: dict[str, Any] = {
                "sourcePath": str(path),
                "destPath": dest_str,
                "format": fmt,
            }
            if sample_rate is not None:
                args["sampleRate"] = sample_rate
            if bit_depth is not None:
                args["bitDepth"] = str(bit_depth)
            if ogg_quality is not None:
                args["oggQuality"] = ogg_quality
            if start is not None:
                args["start"] = start
            if end is not None:
                args["end"] = end
            if processing:
                args["processing"] = dict(processing)
        else:
            rune_format = fmt
            if bit_depth is not None and fmt == "wav":
                rune_format = f"wav{bit_depth}"
            args = {"path": str(path), "output": dest_str, "format": rune_format}
            if sample_rate is not None:
                args["sample_rate"] = sample_rate
            if start is not None:
                args["start"] = start
            if end is not None:
                args["end"] = end
            if processing:
                args["effects"] = dict(processing)
        return self.call_tool("export_sound", args, timeout=300.0)


def default_opencode_config(project_dir: str | Path = ".") -> Path:
    """Return the existing OpenCode config under ``.opencode/`` or the default JSON path."""
    root = Path(project_dir)
    for name in ("opencode.jsonc", "opencode.json"):
        candidate = root / ".opencode" / name
        if candidate.is_file():
            return candidate
    return root / ".opencode" / "opencode.json"


def _ensure_gitignored(
    project_dir: str | Path, config_path: Path, *, dry_run: bool
) -> dict[str, Any] | None:
    project = Path(project_dir).resolve()
    target = config_path.resolve()
    if not (project / ".git").exists():
        return None
    try:
        entry = target.relative_to(project).as_posix()
    except ValueError:
        return None
    ignore_path = project / ".gitignore"
    existing = ignore_path.read_text(encoding="utf-8") if ignore_path.is_file() else ""
    covered = False
    for raw in existing.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "!")):
            continue
        normalized = line.lstrip("/")
        parents = {"/".join(entry.split("/")[:i]) + "/" for i in range(1, entry.count("/") + 1)}
        if normalized == entry or normalized in parents:
            covered = True
            break
    changed = not covered
    if changed and not dry_run:
        updated = existing
        if updated and not updated.endswith("\n"):
            updated += "\n"
        updated += entry + "\n"
        try:
            ignore_path.write_text(updated, encoding="utf-8")
        except OSError as exc:
            raise SlipSoundError(f"cannot write {ignore_path}: {exc}") from exc
    return {"path": str(ignore_path), "entry": entry, "updated": changed}


def install_opencode_mcp(
    connection: SlipSoundConnection,
    *,
    project_dir: str | Path = ".",
    config_path: str | Path | None = None,
    timeout_ms: int = _DEFAULT_TIMEOUT_MS,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Merge the Slip Sound remote MCP entry into a project's ``.opencode/`` config."""
    target = Path(config_path) if config_path is not None else default_opencode_config(project_dir)
    existing: dict[str, Any] = {}
    if target.is_file():
        try:
            parsed = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SlipSoundError(f"cannot parse {target} as JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise SlipSoundError(f"{target} must contain a JSON object")
        existing = parsed
    mcp = existing.setdefault("mcp", {})
    if not isinstance(mcp, dict):
        raise SlipSoundError(f"{target}: 'mcp' must be an object")
    servers = mcp.setdefault("servers", {})
    if not isinstance(servers, dict):
        raise SlipSoundError(f"{target}: 'mcp.servers' must be an object")
    entry = connection.opencode_entry(timeout_ms=timeout_ms)
    changed = servers.get("slip-sound") != entry
    servers["slip-sound"] = entry
    if changed and not dry_run:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(
                json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            os.replace(tmp, target)
        except OSError as exc:
            raise SlipSoundError(f"cannot write {target}: {exc}") from exc
    result: dict[str, Any] = {
        "config_path": str(target),
        "server_name": "slip-sound",
        "url": connection.url,
        "connection_source": str(connection.source) if connection.source else None,
        "timeout_ms": int(timeout_ms),
        "changed": changed,
        "dry_run": dry_run,
    }
    gitignore = _ensure_gitignored(project_dir, target, dry_run=dry_run)
    if gitignore is not None:
        result["gitignore"] = gitignore
    return result


__all__ = [
    "SlipSoundClient",
    "SlipSoundConnection",
    "SlipSoundConnectionError",
    "SlipSoundError",
    "connection_candidates",
    "default_opencode_config",
    "install_opencode_mcp",
    "load_connection",
]
