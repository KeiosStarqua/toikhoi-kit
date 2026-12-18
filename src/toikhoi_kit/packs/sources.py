"""Source adapters for local directories, local archives, git and HTTP archives."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, urlunsplit

from .paths import cache_dir as default_cache_dir

__all__ = ["redact_url", "resolve_source", "source_cache_dir"]

_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
_MAX_MEMBERS = 10_000
_USERINFO_RE = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@")


def redact_url(url: str) -> str:
    """Remove credentials and query/fragment tokens from a URL for messages."""
    if "://" not in url:
        return url
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _sanitize_text(text: str) -> str:
    return _USERINFO_RE.sub(r"\g<scheme>***@", text)


def source_cache_dir(cache_dir: Path | None = None) -> Path:
    """Directory holding managed git/HTTP/archive checkouts."""
    base = Path(cache_dir).expanduser() if cache_dir is not None else default_cache_dir()
    return base / "sources"


def _safe_target(dest: Path, member_name: str) -> Path:
    if not member_name or "\x00" in member_name:
        raise ValueError("archive member has an empty or NUL name")
    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/"):
        raise ValueError(f"archive member is absolute: {member_name!r}")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or any(part == ".." for part in pure.parts):
        raise ValueError(f"archive member escapes destination: {member_name!r}")
    if pure.parts and re.match(r"^[A-Za-z]:", pure.parts[0]):
        raise ValueError(f"archive member has a drive prefix: {member_name!r}")
    target = dest.joinpath(*pure.parts)
    resolved = target.resolve()
    dest_resolved = dest.resolve()
    if resolved != dest_resolved and dest_resolved not in resolved.parents:
        raise ValueError(f"archive member escapes destination: {member_name!r}")
    return target


def _extract_archive(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_MEMBERS:
                raise ValueError("archive has too many members")
            for info in infos:
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ValueError(f"archive symlink member rejected: {info.filename!r}")
                target = _safe_target(dest, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                total_bytes += info.file_size
                if total_bytes > _MAX_ARCHIVE_BYTES:
                    raise ValueError("archive exceeds extraction size limit")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
        return
    try:
        is_tar = tarfile.is_tarfile(archive)
    except OSError:
        is_tar = False
    if not is_tar:
        raise ValueError(f"unsupported archive format: {archive.name}")
    with tarfile.open(archive, "r:*") as tf:
        members = tf.getmembers()
        if len(members) > _MAX_MEMBERS:
            raise ValueError("archive has too many members")
        for member in members:
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"archive member type rejected: {member.name!r}")
            target = _safe_target(dest, member.name)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            total_bytes += member.size
            if total_bytes > _MAX_ARCHIVE_BYTES:
                raise ValueError("archive exceeds extraction size limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = tf.extractfile(member)
            if source is None:
                raise ValueError(f"cannot extract archive member: {member.name!r}")
            with source, target.open("wb") as out:
                shutil.copyfileobj(source, out)


def _collapse_single_root(directory: Path) -> Path:
    entries = list(directory.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return directory


def _extract_to_cache(archive: Path, sources_root: Path, key: str) -> Path:
    dest = sources_root / f"archive-{key}"
    if dest.is_dir():
        return _collapse_single_root(dest)
    sources_root.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix=".archive-", dir=str(sources_root)))
    try:
        _extract_archive(archive, temp_dir)
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(temp_dir, dest)
        return _collapse_single_root(dest)
    except BaseException:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def _resolve_local(source: str, sources_root: Path) -> Path:
    path = Path(source).expanduser()
    if not path.exists():
        raise ValueError(f"local pack source does not exist: {path}")
    path = path.resolve()
    if path.is_dir():
        return path
    if path.is_file():
        stat = path.stat()
        digest = hashlib.sha256(f"{path}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()).hexdigest()[
            :20
        ]
        return _extract_to_cache(path, sources_root, digest)
    raise ValueError(f"local pack source is not a directory or archive: {path}")


def _resolve_http(source: str, sources_root: Path) -> Path:
    import httpx

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:20]
    dest = sources_root / f"archive-{digest}"
    if dest.is_dir():
        return _collapse_single_root(dest)
    sources_root.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".download-", suffix=".archive", dir=sources_root)
    os.close(fd)
    archive = Path(temp_name)
    try:
        total = 0
        with (
            httpx.Client(follow_redirects=True, timeout=60.0) as client,
            client.stream("GET", source) as response,
        ):
            response.raise_for_status()
            with archive.open("wb") as handle:
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > _MAX_ARCHIVE_BYTES:
                        raise ValueError("download exceeds maximum archive size")
                    handle.write(chunk)
        return _extract_to_cache(archive, sources_root, digest)
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(f"failed to fetch archive from {redact_url(source)}: {exc}") from exc
    finally:
        try:
            archive.unlink()
        except OSError:
            pass


def _resolve_git(source: str, revision: str | None, sources_root: Path) -> Path:
    url = source.removeprefix("git+")
    key_src = f"{url}\0{revision or 'HEAD'}"
    digest = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:20]
    dest = sources_root / f"git-{digest}"
    if dest.is_dir():
        return dest
    sources_root.mkdir(parents=True, exist_ok=True)
    temp_parent = Path(tempfile.mkdtemp(prefix=".git-", dir=str(sources_root)))
    clone_dir = temp_parent / "repo"
    env = os.environ.copy()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        clone = subprocess.run(
            ["git", "clone", "--quiet", "--", url, str(clone_dir)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        if clone.returncode != 0:
            detail = _sanitize_text((clone.stderr or clone.stdout or "").strip())
            raise ValueError(f"git clone failed for {redact_url(url)}: {detail or 'unknown error'}")
        if revision:
            checkout = subprocess.run(
                ["git", "-C", str(clone_dir), "checkout", "--quiet", revision],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            if checkout.returncode != 0:
                fetch = subprocess.run(
                    ["git", "-C", str(clone_dir), "fetch", "--quiet", "origin", revision],
                    capture_output=True,
                    text=True,
                    env=env,
                    check=False,
                )
                if fetch.returncode == 0:
                    checkout = subprocess.run(
                        ["git", "-C", str(clone_dir), "checkout", "--quiet", "FETCH_HEAD"],
                        capture_output=True,
                        text=True,
                        env=env,
                        check=False,
                    )
            if checkout.returncode != 0:
                detail = _sanitize_text((checkout.stderr or checkout.stdout or "").strip())
                raise ValueError(
                    f"git checkout {revision!r} failed for {redact_url(url)}: "
                    f"{detail or 'unknown error'}"
                )
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(clone_dir, dest)
        return dest
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(
            f"failed to resolve git source {redact_url(url)}: {_sanitize_text(str(exc))}"
        ) from exc
    finally:
        shutil.rmtree(temp_parent, ignore_errors=True)


def resolve_source(
    source: str,
    *,
    source_type: str | None = None,
    revision: str | None = None,
    cache_dir: Path | None = None,
) -> Path:
    """Resolve a local, git or HTTP/archive pack source to a local directory."""
    text = str(source).strip()
    if not text:
        raise ValueError("source must not be empty")
    resolved_type = source_type
    if resolved_type is None:
        if text.startswith(("git+", "http://", "https://")) and not text.endswith(".zip"):
            resolved_type = "git" if text.startswith("git+") else "http"
        elif text.startswith(("http://", "https://")):
            resolved_type = "http"
        else:
            resolved_type = "local"
    if resolved_type not in ("local", "git", "http"):
        raise ValueError("source_type must be local, git or http")
    root = source_cache_dir(cache_dir)
    if resolved_type == "local":
        return _resolve_local(text, root)
    if resolved_type == "git":
        return _resolve_git(text, revision, root)
    return _resolve_http(text, root)
