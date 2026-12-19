"""here.now hosting client: publish a directory as a live Site."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

DEFAULT_BASE_URL = "https://here.now"
_TRUSTED_BASE_URLS = frozenset({"https://here.now", "https://api.here.now"})

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".xml": "application/xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".ico": "image/x-icon",
    ".wasm": "application/wasm",
}


class HereNowError(RuntimeError):
    """here.now API or upload failure."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | None = None,
        details: dict[str, Any] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.details = details or {}
        self.retryable = retryable


@dataclass
class SiteFile:
    """A file collected for publication."""

    path: Path
    relative: str
    size: int
    content_type: str
    sha256: str


@dataclass
class PublishResult:
    """Outcome of a successful here.now publication."""

    site_url: str
    slug: str
    action: str
    auth_mode: str
    persistence: str
    version_id: str
    files: int
    skipped: int = 0
    primary_url: str | None = None
    account_url: str | None = None
    claim_url: str | None = None
    expires_at: str | None = None
    folder: str | None = None
    warnings: list[str] = field(default_factory=list)
    state_file: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "site_url": self.site_url,
            "primary_url": self.primary_url or self.site_url,
            "slug": self.slug,
            "action": self.action,
            "auth_mode": self.auth_mode,
            "persistence": self.persistence,
            "version_id": self.version_id,
            "files": self.files,
            "skipped": self.skipped,
            "claim_url": self.claim_url,
            "expires_at": self.expires_at,
            "account_url": self.account_url,
            "folder": self.folder,
            "warnings": list(self.warnings),
            "state_file": self.state_file,
        }


def credentials_path() -> Path:
    """Location of the here.now API key file."""
    return Path.home() / ".herenow" / "credentials"


def resolve_api_key(api_key: str | None = None) -> tuple[str | None, str]:
    """Resolve a here.now API key: explicit > HERENOW_API_KEY > credentials file."""
    if api_key:
        return api_key.strip(), "flag"
    env_key = os.environ.get("HERENOW_API_KEY", "").strip()
    if env_key:
        return env_key, "env"
    path = credentials_path()
    if path.is_file():
        key = path.read_text(encoding="utf-8").strip()
        if key:
            return key, "credentials"
    return None, "none"


def guess_content_type(path: str | Path) -> str:
    """Best-effort MIME type for a site file."""
    suffix = Path(path).suffix.lower()
    if suffix in _CONTENT_TYPES:
        return _CONTENT_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _should_skip(relative: Path) -> bool:
    parts = relative.parts
    if any(part in {".git", "__pycache__"} for part in parts):
        return True
    if parts[-1] == ".DS_Store":
        return True
    rel = relative.as_posix()
    if rel in {".herenow/state.json", ".herenow/fork-meta.json", ".herenow/credentials"}:
        return True
    name = relative.name.lower()
    if name == ".env":
        return True
    return bool(
        name.startswith(".env.") and name not in {".env.example", ".env.sample", ".env.template"}
    )


def collect_site_files(site_dir: str | Path) -> list[SiteFile]:
    """Collect publishable files with sizes, MIME types and SHA-256 hashes."""
    root = Path(site_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"site directory not found: {root}")
    files: list[SiteFile] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if _should_skip(relative):
            continue
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        files.append(
            SiteFile(
                path=path,
                relative=relative.as_posix(),
                size=path.stat().st_size,
                content_type=guess_content_type(path),
                sha256=digest.hexdigest(),
            )
        )
    return files


def _normalize_client(client: str) -> str:
    value = re.sub(r"[^a-z0-9._-]+", "-", client.lower()).strip("-")
    return value or "toikhoi-kit"


def _error_from_response(response: httpx.Response, fallback: str) -> HereNowError:
    payload: Any = None
    try:
        payload = response.json()
    except ValueError:
        payload = None
    message = fallback
    code: str | None = None
    details: dict[str, Any] | None = None
    retry_after: float | None = None
    if isinstance(payload, dict):
        err = payload.get("error")
        message = str(err or payload.get("message") or fallback)
        code = payload.get("code") if isinstance(payload.get("code"), str) else None
        details = payload.get("details") if isinstance(payload.get("details"), dict) else None
        raw_retry = payload.get("retry_after", payload.get("retryAfter"))
        if isinstance(raw_retry, (int, float)):
            retry_after = float(raw_retry)
    if code is None:
        code = "version_conflict" if "version_conflict" in message else None
    if code == "version_conflict":
        message = f"{message} (use overwrite/--overwrite to replace the live Site)"
    error = HereNowError(
        message,
        code=code,
        status=response.status_code,
        details=details,
        retryable=response.status_code >= 500,
    )
    if retry_after is not None:
        error.details["retry_after"] = retry_after
    return error


def _read_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        return {"publishes": {}}
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"publishes": {}}
    if not isinstance(payload, dict):
        return {"publishes": {}}
    publishes = payload.get("publishes")
    if not isinstance(publishes, dict):
        payload["publishes"] = {}
    return payload


@dataclass
class HostedSite:
    """One here.now Site in an account's Site list."""

    slug: str
    site_url: str
    updated_at: str = ""
    expires_at: str | None = None
    status: str = ""
    current_version_id: str | None = None
    pending_version_id: str | None = None
    folder_id: str | None = None
    folder_name: str | None = None
    primary_url: str | None = None
    display_name: str | None = None
    display_description: str | None = None
    ownership: str | None = None
    workspace_name: str | None = None
    workspace_subdomain: str | None = None
    content_updated_at: str | None = None
    custom_urls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "site_url": self.site_url,
            "updated_at": self.updated_at,
            "expires_at": self.expires_at,
            "status": self.status,
            "current_version_id": self.current_version_id,
            "pending_version_id": self.pending_version_id,
            "folder_id": self.folder_id,
            "folder_name": self.folder_name,
            "primary_url": self.primary_url,
            "custom_urls": list(self.custom_urls),
            "display_name": self.display_name,
            "display_description": self.display_description,
            "ownership": self.ownership,
            "workspace_name": self.workspace_name,
            "workspace_subdomain": self.workspace_subdomain,
            "content_updated_at": self.content_updated_at,
        }


@dataclass
class HostedSiteList:
    """Result of listing here.now Sites in the selected account."""

    sites: list[HostedSite] = field(default_factory=list)
    next_cursor: str | None = None
    scope: str | None = None
    auth_mode: str = "authenticated"
    account: str | None = None
    base_url: str = DEFAULT_BASE_URL

    def to_dict(self) -> dict[str, Any]:
        return {
            "sites": [site.to_dict() for site in self.sites],
            "count": len(self.sites),
            "next_cursor": self.next_cursor,
            "scope": self.scope,
            "auth_mode": self.auth_mode,
            "account": self.account,
            "base_url": self.base_url,
        }


def _hosted_site_from_payload(item: dict[str, Any]) -> HostedSite:
    folder = item.get("folder")
    folder_id = folder.get("id") if isinstance(folder, dict) else None
    folder_name = folder.get("name") if isinstance(folder, dict) else None
    workspace = item.get("workspace")
    workspace_name = workspace.get("displayName") if isinstance(workspace, dict) else None
    workspace_subdomain = workspace.get("subdomain") if isinstance(workspace, dict) else None

    def optional_str(value: Any) -> str | None:
        return value if isinstance(value, str) else None

    slug = item.get("slug")
    site_url = item.get("siteUrl")
    if not isinstance(slug, str) or not isinstance(site_url, str):
        raise HereNowError("here.now site list entry missing slug/siteUrl")
    return HostedSite(
        slug=slug,
        site_url=site_url,
        updated_at=optional_str(item.get("updatedAt")) or "",
        expires_at=optional_str(item.get("expiresAt")),
        status=optional_str(item.get("status")) or "",
        current_version_id=optional_str(item.get("currentVersionId")),
        pending_version_id=optional_str(item.get("pendingVersionId")),
        folder_id=optional_str(folder_id),
        folder_name=optional_str(folder_name),
        primary_url=optional_str(item.get("primaryUrl")),
        display_name=optional_str(item.get("displayName")),
        display_description=optional_str(item.get("displayDescription")),
        ownership=optional_str(item.get("ownership")),
        workspace_name=optional_str(workspace_name),
        workspace_subdomain=optional_str(workspace_subdomain),
        content_updated_at=optional_str(item.get("contentUpdatedAt")),
    )


def list_sites(
    *,
    api_key: str | None = None,
    base_url: str = DEFAULT_BASE_URL,
    account: str | None = None,
    scope_all: bool = False,
    folder: str | None = None,
    limit: int = 100,
    cursor: str | None = None,
    all_pages: bool = False,
    max_pages: int = 20,
    client: str = "toikhoi-kit",
    allow_nonherenow_base_url: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> HostedSiteList:
    """List Sites visible to the authenticated here.now account.

    ``scope_all`` lists personal, shared and workspace Sites (cannot be combined with
    ``account`` or ``folder``, matching the here.now API contract).
    """
    key, _source = resolve_api_key(api_key)
    if not key:
        raise HereNowError(
            "here.now API key required to list account Sites; "
            "set HERENOW_API_KEY or ~/.herenow/credentials",
            code="authentication_required",
        )
    base = base_url.rstrip("/")
    if base not in _TRUSTED_BASE_URLS and not allow_nonherenow_base_url:
        raise ValueError(
            "refusing to send an API key to a non-default base URL "
            "(here.now or api.here.now); pass allow_nonherenow_base_url to override"
        )
    if scope_all and (account or folder):
        raise ValueError("scope_all cannot be combined with account or folder")
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    headers = {
        "accept": "application/json",
        "x-herenow-client": _normalize_client(client),
        "authorization": f"Bearer {key}",
    }
    if account:
        headers["x-herenow-account"] = account

    sites: list[HostedSite] = []
    next_cursor = cursor
    scope: str | None = None
    pages = 0
    try:
        with httpx.Client(
            base_url=base,
            timeout=httpx.Timeout(30.0, connect=15.0),
            transport=transport,
            follow_redirects=True,
        ) as http:
            while True:
                params: dict[str, str | int] = {"limit": limit}
                if scope_all:
                    params["scope"] = "all"
                if folder:
                    params["folder"] = folder
                if next_cursor:
                    params["cursor"] = next_cursor
                response = http.get("/api/v1/publishes", params=params, headers=headers)
                if response.status_code >= 400:
                    raise _error_from_response(response, "here.now list Sites failed")
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise HereNowError(
                        f"here.now returned non-JSON Site list: {response.text[:200]}",
                        status=response.status_code,
                    ) from exc
                if not isinstance(payload, dict) or not isinstance(payload.get("publishes"), list):
                    raise HereNowError("unexpected here.now Site list response")
                for item in payload["publishes"]:
                    if isinstance(item, dict):
                        sites.append(_hosted_site_from_payload(item))
                raw_scope = payload.get("scope")
                if isinstance(raw_scope, str):
                    scope = raw_scope
                raw_next = payload.get("nextCursor")
                next_cursor = raw_next if isinstance(raw_next, str) and raw_next else None
                pages += 1
                if not all_pages or not next_cursor or pages >= max_pages:
                    break

            # Attach custom-domain mounts and the primary URL per Site. Best effort:
            # older accounts / restricted scopes may not expose /domains or /primary-domain.
            by_slug: dict[str, list[str]] = {}
            try:
                domains_response = http.get("/api/v1/domains", headers=headers)
                if domains_response.status_code < 400:
                    domains_payload = domains_response.json()
                    domains = (
                        domains_payload.get("domains")
                        if isinstance(domains_payload, dict)
                        else None
                    )
                    if isinstance(domains, list):
                        for domain_item in domains:
                            if not isinstance(domain_item, dict):
                                continue
                            domain_name = domain_item.get("domain")
                            mounts = domain_item.get("mounts")
                            if not isinstance(domain_name, str) or not isinstance(mounts, list):
                                continue
                            for mount in mounts:
                                if not isinstance(mount, dict):
                                    continue
                                mount_slug = mount.get("slug")
                                mount_path = mount.get("mount_path")
                                path_part = (
                                    mount_path.strip("/") if isinstance(mount_path, str) else ""
                                )
                                url = (
                                    f"https://{domain_name}/{path_part}/"
                                    if path_part
                                    else f"https://{domain_name}/"
                                )
                                if isinstance(mount_slug, str):
                                    urls = by_slug.setdefault(mount_slug, [])
                                    if url not in urls:
                                        urls.append(url)
            except (httpx.HTTPError, ValueError):
                by_slug = {}

            primary_by_slug: dict[str, str] = {}
            for site_slug in by_slug:
                try:
                    primary_response = http.get(
                        f"/api/v1/publish/{site_slug}/primary-domain", headers=headers
                    )
                    if primary_response.status_code >= 400:
                        continue
                    primary_payload = primary_response.json()
                    primary = (
                        primary_payload.get("primary")
                        if isinstance(primary_payload, dict)
                        else None
                    )
                    url = primary.get("url") if isinstance(primary, dict) else None
                    if isinstance(url, str) and url:
                        primary_by_slug[site_slug] = url
                except (httpx.HTTPError, ValueError):
                    continue

            for site in sites:
                urls = by_slug.get(site.slug, [])
                if urls:
                    site.custom_urls = list(urls)
                if site.slug in primary_by_slug:
                    site.primary_url = primary_by_slug[site.slug]
    except httpx.HTTPError as exc:
        raise HereNowError(f"here.now request failed: {exc}", retryable=True) from exc

    return HostedSiteList(
        sites=sites,
        next_cursor=next_cursor,
        scope=scope if scope_all else None,
        auth_mode="authenticated",
        account=account,
        base_url=base,
    )


def publish_site(
    site_dir: str | Path,
    *,
    slug: str | None = None,
    title: str | None = None,
    description: str | None = None,
    api_key: str | None = None,
    base_url: str = DEFAULT_BASE_URL,
    claim_token: str | None = None,
    overwrite: bool = False,
    folder: str | None = None,
    client: str = "toikhoi-kit",
    allow_nonherenow_base_url: bool = False,
    transport: httpx.BaseTransport | None = None,
    finalize_timeout_s: float = 900.0,
    sleep: Any = time.sleep,
) -> PublishResult:
    """Publish a local directory to here.now and return the live Site details."""
    root = Path(site_dir)
    files = collect_site_files(root)
    if not files:
        raise ValueError(f"site directory has no publishable files: {root}")

    base = base_url.rstrip("/")
    key, _source = resolve_api_key(api_key)
    if key and base not in _TRUSTED_BASE_URLS and not allow_nonherenow_base_url:
        raise ValueError(
            "refusing to send an API key to a non-default base URL "
            "(here.now or api.here.now); pass allow_nonherenow_base_url to override"
        )

    state_path = root / ".herenow" / "state.json"
    state = _read_state(state_path)
    entry = state["publishes"].get(slug, {}) if isinstance(slug, str) else {}
    if not isinstance(entry, dict):
        entry = {}
    if slug and not claim_token:
        stored_token = entry.get("claimToken")
        if isinstance(stored_token, str):
            claim_token = stored_token
    base_version_id: str | None = None
    if slug and not overwrite:
        stored_version = entry.get("versionId")
        stored_path = entry.get("path")
        if isinstance(stored_version, str) and stored_path == str(root.resolve()):
            base_version_id = stored_version

    body: dict[str, Any] = {
        "files": [
            {
                "path": item.relative,
                "size": item.size,
                "contentType": item.content_type,
                "hash": item.sha256,
            }
            for item in files
        ]
    }
    if title or description:
        viewer: dict[str, str] = {}
        if title:
            viewer["title"] = title
        if description:
            viewer["description"] = description
        body["viewer"] = viewer
    if claim_token and slug:
        body["claimToken"] = claim_token
    if folder:
        body["folder"] = folder
    if base_version_id:
        body["baseVersionId"] = base_version_id

    headers = {
        "content-type": "application/json",
        "x-herenow-client": _normalize_client(client),
    }
    if key:
        headers["authorization"] = f"Bearer {key}"

    try:
        with httpx.Client(
            base_url=base,
            timeout=httpx.Timeout(60.0, connect=15.0),
            transport=transport,
            follow_redirects=True,
        ) as http:
            if slug:
                response = http.put(f"/api/v1/publish/{slug}", json=body, headers=headers)
            else:
                response = http.post("/api/v1/publish", json=body, headers=headers)
            if response.status_code >= 400:
                raise _error_from_response(response, "here.now publish failed")
            try:
                created = response.json()
            except ValueError as exc:
                raise HereNowError(
                    f"here.now returned non-JSON publish response: {response.text[:200]}",
                    status=response.status_code,
                ) from exc
            if not isinstance(created, dict) or not isinstance(created.get("upload"), dict):
                raise HereNowError("unexpected here.now publish response")

            out_slug = created.get("slug")
            site_url = created.get("siteUrl")
            if not isinstance(out_slug, str) or not isinstance(site_url, str):
                raise HereNowError("here.now publish response did not include slug/siteUrl")
            upload = created["upload"]
            version_id = upload.get("versionId")
            finalize_url = upload.get("finalizeUrl")
            uploads = upload.get("uploads") or []
            skipped = upload.get("skipped") or []
            if not isinstance(version_id, str) or not isinstance(finalize_url, str):
                raise HereNowError("here.now publish response missing upload targets")

            file_map = {item.relative: item.path for item in files}
            for item in uploads:
                if not isinstance(item, dict):
                    continue
                upload_path = item.get("path")
                upload_url = item.get("url")
                if not isinstance(upload_path, str) or not isinstance(upload_url, str):
                    raise HereNowError("invalid upload entry from here.now")
                local_file = file_map.get(upload_path)
                if local_file is None:
                    raise HereNowError(f"missing local file for upload: {upload_path}")
                upload_headers: dict[str, str] = {}
                raw_headers = item.get("headers")
                if isinstance(raw_headers, dict):
                    upload_headers = {str(k): str(v) for k, v in raw_headers.items()}
                uploaded = http.put(
                    upload_url,
                    content=local_file.read_bytes(),
                    headers=upload_headers,
                )
                if uploaded.status_code < 200 or uploaded.status_code >= 300:
                    raise HereNowError(
                        f"upload failed for {upload_path} (HTTP {uploaded.status_code})",
                        status=uploaded.status_code,
                        retryable=uploaded.status_code >= 500,
                    )

            deadline = time.monotonic() + finalize_timeout_s
            final_data: dict[str, Any] = {}
            live_version_id = ""
            while True:
                try:
                    finish = http.post(
                        finalize_url,
                        json={"versionId": version_id},
                        headers=headers,
                    )
                except httpx.HTTPError as exc:
                    if time.monotonic() >= deadline:
                        raise HereNowError(
                            f"finalize did not answer within {finalize_timeout_s}s: {exc}",
                            retryable=True,
                        ) from exc
                    sleep(5)
                    continue
                payload: Any = None
                try:
                    payload = finish.json()
                except ValueError:
                    payload = None
                is_object = isinstance(payload, dict)
                if 200 <= finish.status_code < 300 and is_object:
                    data_obj = payload
                    if not data_obj.get("error") and isinstance(
                        data_obj.get("currentVersionId"), str
                    ):
                        final_data = data_obj
                        live_version_id = data_obj["currentVersionId"]
                        break
                code = payload.get("code") if is_object else None
                retry_after_raw = (
                    payload.get("retry_after", payload.get("retryAfter")) if is_object else None
                )
                retry_after = (
                    float(retry_after_raw) if isinstance(retry_after_raw, (int, float)) else 10.0
                )
                retryable_finalize = code == "finalize_in_flight" or (
                    finish.status_code >= 500 and isinstance(retry_after_raw, (int, float))
                )
                if retryable_finalize:
                    if time.monotonic() + retry_after > deadline:
                        raise HereNowError(
                            f"finalize did not finish within {finalize_timeout_s}s",
                            retryable=True,
                        )
                    sleep(retry_after)
                    continue
                if finish.status_code >= 400:
                    raise _error_from_response(finish, "here.now finalize failed")
                raise HereNowError(
                    "finalize failed: the response did not name the live version",
                    status=finish.status_code,
                )
    except httpx.HTTPError as exc:
        raise HereNowError(f"here.now request failed: {exc}", retryable=True) from exc

    action = "update" if slug else "create"
    auth_mode = "authenticated" if key else "anonymous"
    expires_at = created.get("expiresAt") if isinstance(created.get("expiresAt"), str) else None
    if auth_mode == "anonymous":
        persistence = "expires_24h"
    elif expires_at:
        persistence = "expires_at"
    else:
        persistence = "permanent"

    response_claim_token = created.get("claimToken")
    claim_url = created.get("claimUrl") if isinstance(created.get("claimUrl"), str) else None
    if claim_token:
        entry["claimToken"] = claim_token
    if isinstance(response_claim_token, str) and response_claim_token:
        entry["claimToken"] = response_claim_token
    if claim_url:
        entry["claimUrl"] = claim_url
    entry["siteUrl"] = site_url
    if live_version_id:
        entry["versionId"] = live_version_id
    entry["path"] = str(root.resolve())
    if expires_at:
        entry["expiresAt"] = expires_at
    state["publishes"][out_slug] = entry
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_name(state_path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, state_path)

    raw_warnings = final_data.get("warnings")
    warnings = [str(item) for item in raw_warnings] if isinstance(raw_warnings, list) else []
    primary_url = final_data.get("primaryUrl") or created.get("primaryUrl")
    account_url = final_data.get("accountUrl") or created.get("accountUrl")
    folder_name: str | None = None
    raw_folder = created.get("folder")
    if isinstance(raw_folder, dict) and isinstance(raw_folder.get("name"), str):
        folder_name = raw_folder["name"]
    return PublishResult(
        site_url=site_url,
        slug=out_slug,
        action=action,
        auth_mode=auth_mode,
        persistence=persistence,
        version_id=live_version_id,
        files=len(files),
        skipped=len(skipped) if isinstance(skipped, list) else 0,
        primary_url=primary_url if isinstance(primary_url, str) else None,
        account_url=account_url if isinstance(account_url, str) else None,
        claim_url=claim_url,
        expires_at=expires_at,
        folder=folder_name,
        warnings=warnings,
        state_file=str(state_path),
    )


__all__ = [
    "DEFAULT_BASE_URL",
    "HereNowError",
    "HostedSite",
    "HostedSiteList",
    "PublishResult",
    "SiteFile",
    "collect_site_files",
    "credentials_path",
    "guess_content_type",
    "list_sites",
    "publish_site",
    "resolve_api_key",
]
