"""Tests for local/archive/git source resolution."""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from toikhoi_kit.packs import load_pack, redact_url, resolve_source, source_cache_dir


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOIKHOI_KIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TOIKHOI_KIT_CONFIG_DIR", str(tmp_path / "config"))


def _write_pack(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pack.toml").write_text(
        'schema_version = 1\n[pack]\nid = "acme/archive"\nname = "Archive"\n'
        'version = "1.0.0"\nlicense = "MIT"\n'
        '[collections]\ninclude = ["collections/**/*.yaml"]\n',
        encoding="utf-8",
    )
    (root / "collections").mkdir(exist_ok=True)
    (root / "collections/a.yaml").write_text(
        "schema_version: 1\ncollection:\n  id: a.one\nassets:\n"
        "  - id: a1\n    name: A1\n    path: a.wav\n    kind: fx\n",
        encoding="utf-8",
    )
    return root


def test_resolve_local_directory_and_pack(tmp_path: Path) -> None:
    root = _write_pack(tmp_path / "pack")
    resolved = resolve_source(str(root), source_type="local")
    assert resolved == root.resolve()
    pack = load_pack(resolved)
    assert pack.id == "acme/archive"
    assert source_cache_dir(tmp_path / "custom").name == "sources"


def test_resolve_local_zip_strips_single_root(tmp_path: Path) -> None:
    root = _write_pack(tmp_path / "pack")
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in root.rglob("*"):
            if path.is_file():
                zf.write(path, f"bundle/{path.relative_to(root).as_posix()}")
    resolved = resolve_source(str(archive), source_type="local", cache_dir=tmp_path / "cache")
    assert resolved.is_dir()
    assert (resolved / "pack.toml").is_file()
    assert load_pack(resolved).id == "acme/archive"
    assert resolve_source(str(archive)) == resolved


def test_resolve_local_archive_rejects_traversal_and_symlink(tmp_path: Path) -> None:
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "bad")
    with pytest.raises(ValueError, match="escapes"):
        resolve_source(str(bad_zip), source_type="local", cache_dir=tmp_path / "cache")

    bad_tar = tmp_path / "bad.tar.gz"
    with tarfile.open(bad_tar, "w:gz") as tf:
        info = tarfile.TarInfo("link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        info.size = 0
        tf.addfile(info)
    with pytest.raises(ValueError, match="rejected"):
        resolve_source(str(bad_tar), source_type="local", cache_dir=tmp_path / "cache")

    ok_tar = tmp_path / "ok.tar.gz"
    with tarfile.open(ok_tar, "w:gz") as tf:
        pack = _write_pack(tmp_path / "tar-pack")
        for path in pack.rglob("*"):
            if path.is_file():
                tf.add(path, arcname=path.relative_to(pack).as_posix())
    resolved = resolve_source(str(ok_tar), source_type="local", cache_dir=tmp_path / "cache")
    assert load_pack(resolved).id == "acme/archive"


def test_resolve_git_local_repo_and_revision(tmp_path: Path) -> None:
    if shutil.which("git") is None:
        pytest.skip("git CLI not available")
    repo = _write_pack(tmp_path / "repo")
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )

    def run(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            env=env,
        )

    subprocess.run(["git", "init", "--quiet", "-b", "main", str(repo)], check=True)
    run("add", ".")
    run("commit", "-m", "initial")
    resolved = resolve_source(
        f"git+{repo}", source_type="git", revision="main", cache_dir=tmp_path / "cache"
    )
    assert (resolved / "pack.toml").is_file()
    assert load_pack(resolved).id == "acme/archive"
    # cached checkout is reused
    assert (
        resolve_source(
            f"git+{repo}", source_type="git", revision="main", cache_dir=tmp_path / "cache"
        )
        == resolved
    )


def test_resolve_errors_and_redact_url(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        resolve_source(str(tmp_path / "missing"), source_type="local")
    with pytest.raises(ValueError):
        resolve_source("", source_type="local")
    with pytest.raises(ValueError):
        resolve_source("https://example.invalid/x.zip", source_type="bogus")
    with pytest.raises(ValueError, match="credentialed"):
        from toikhoi_kit.packs import PackRegistry

        PackRegistry(tmp_path / "cfg").add(
            "acme/demo",
            "https://user:secret@example.com/pack.zip",
            source_type="http",
        )
    assert redact_url("https://user:secret@example.com/path?a=token#frag") == (
        "https://example.com/path"
    )
    assert redact_url("not a url") == "not a url"
    # Unsupported archive type inside local file
    junk = tmp_path / "junk.bin"
    junk.write_bytes(b"not an archive")
    with pytest.raises(ValueError, match="unsupported archive"):
        resolve_source(str(junk), source_type="local", cache_dir=tmp_path / "cache")
