"""Showcase site builder, bundled template and here.now client tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.web import (
    HereNowError,
    build_site,
    collect_site_files,
    load_site_manifest,
    publish_site,
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_herenow_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("HERENOW_API_KEY", raising=False)


def _manifest(tmp_path: Path) -> Path:
    (tmp_path / "beat.wav").write_bytes(b"RIFF-beat")
    (tmp_path / "final.wav").write_bytes(b"RIFF-final")
    path = tmp_path / "site.yaml"
    path.write_text(
        """
title: "Test <Show>"
eyebrow: "Demo"
subtitle: "All versions"
meta: ["107 BPM", "F major"]
footer: "Footer"
sections:
  - id: v1
    title: "Version One"
    subtitle: "First"
    description: "Desc"
    badge: "Live"
    featured: true
    chips: ["wav", "beat"]
    audio:
      - label: "Beat"
        file: "beat.wav"
        note: "WAV"
        kind: "beat"
      - label: "Final"
        file: "final.wav"
        note: "WAV"
        kind: "final"
  - id: v2
    title: "No audio"
    empty_note: "Coming soon"
""".strip(),
        encoding="utf-8",
    )
    return path


def test_build_site_uses_bundled_template_and_copies_audio(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    out = tmp_path / "dist"
    result = build_site(manifest, source_dir=tmp_path, out_dir=out)
    assert result.sections == 2
    assert sorted(result.audio_files) == ["audio/v1-1-beat.wav", "audio/v1-2-final.wav"]
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "Test &lt;Show&gt;" in html
    assert "Version One" in html
    assert 'data-kind="final"' in html
    assert "Coming soon" in html
    assert 'id="theme-toggle"' in html
    assert 'id="ph-play"' in html
    assert "prefers-reduced-motion" in html
    assert (out / "audio" / "v1-1-beat.wav").read_bytes() == b"RIFF-beat"

    with pytest.raises(ValueError, match="already exists"):
        build_site(manifest, source_dir=tmp_path, out_dir=out)
    forced = build_site(manifest, source_dir=tmp_path, out_dir=out, force=True)
    assert forced.sections == 2


def test_manifest_rejects_missing_audio_source(tmp_path):
    (tmp_path / "bad.yaml").write_text(
        "title: Bad\nsections:\n  - title: One\n    audio:\n      - label: X\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="exactly one"):
        load_site_manifest(tmp_path / "bad.yaml")


def test_collect_site_files_skips_secrets_and_state(tmp_path):
    (tmp_path / "index.html").write_text("<h1>Hi</h1>", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    (tmp_path / ".env.example").write_text("EXAMPLE=1", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret", encoding="utf-8")
    (tmp_path / ".herenow").mkdir()
    (tmp_path / ".herenow" / "state.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".herenow" / "proxy.json").write_text("{}", encoding="utf-8")
    names = sorted(item.relative for item in collect_site_files(tmp_path))
    assert names == [".env.example", ".herenow/proxy.json", "index.html"]


def test_publish_create_then_update_with_state(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    build_site(manifest, source_dir=tmp_path, out_dir=tmp_path / "dist")
    site_dir = tmp_path / "dist"
    calls: list[dict[str, Any]] = []
    finalize_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal finalize_calls
        body: Any = None
        if request.content and request.headers.get("content-type", "").startswith(
            "application/json"
        ):
            body = json.loads(request.content)
        calls.append(
            {
                "method": request.method,
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": body,
            }
        )
        if request.method in {"POST", "PUT"} and request.url.path == "/api/v1/publish":
            files = body["files"]
            return httpx.Response(
                200,
                json={
                    "slug": "demo-slug",
                    "siteUrl": "https://demo-slug.here.now/",
                    "upload": {
                        "versionId": "ver-1",
                        "finalizeUrl": "https://here.now/api/v1/publish/demo-slug/finalize",
                        "uploads": [
                            {
                                "path": item["path"],
                                "url": f"https://storage.test/{item['path']}",
                                "headers": {"Content-Type": item["contentType"]},
                            }
                            for item in files
                        ],
                        "skipped": [],
                    },
                    "claimToken": "claim-token",
                    "claimUrl": "https://here.now/c/claim-token",
                },
            )
        if request.method == "PUT" and request.url.path == "/api/v1/publish/demo-slug":
            files = body["files"]
            return httpx.Response(
                200,
                json={
                    "slug": "demo-slug",
                    "siteUrl": "https://demo-slug.here.now/",
                    "upload": {
                        "versionId": "ver-2",
                        "finalizeUrl": "https://here.now/api/v1/publish/demo-slug/finalize",
                        "uploads": [],
                        "skipped": [item["path"] for item in files],
                    },
                },
            )
        if request.method == "PUT" and request.url.host == "storage.test":
            return httpx.Response(200)
        if request.method == "POST" and request.url.path.endswith("/finalize"):
            finalize_calls += 1
            return httpx.Response(
                200,
                json={
                    "currentVersionId": f"live-{finalize_calls}",
                    "warnings": ["check proxy"] if finalize_calls == 1 else [],
                    "primaryUrl": "https://demo-slug.here.now/",
                },
            )
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    created = publish_site(
        site_dir,
        api_key="secret-key",
        title="Demo",
        description="Desc",
        transport=transport,
    )
    assert created.site_url == "https://demo-slug.here.now/"
    assert created.slug == "demo-slug"
    assert created.action == "create"
    assert created.auth_mode == "authenticated"
    assert created.persistence == "permanent"
    assert created.version_id == "live-1"
    assert created.files == 3
    assert created.warnings == ["check proxy"]
    create_call = calls[0]
    assert create_call["headers"]["authorization"] == "Bearer secret-key"
    assert create_call["headers"]["x-herenow-client"] == "toikhoi-kit"
    assert create_call["body"]["viewer"] == {"title": "Demo", "description": "Desc"}
    assert all(len(item["hash"]) == 64 for item in create_call["body"]["files"])
    upload_calls = [c for c in calls if c["method"] == "PUT" and "storage.test" in c["url"]]
    assert len(upload_calls) == 3
    assert all("authorization" not in call["headers"] for call in upload_calls)
    state = json.loads((site_dir / ".herenow" / "state.json").read_text(encoding="utf-8"))
    assert state["publishes"]["demo-slug"]["versionId"] == "live-1"
    assert state["publishes"]["demo-slug"]["claimToken"] == "claim-token"
    assert state["publishes"]["demo-slug"]["path"] == str(site_dir.resolve())

    updated = publish_site(
        site_dir,
        slug="demo-slug",
        api_key="secret-key",
        transport=transport,
    )
    assert updated.action == "update"
    assert updated.version_id == "live-2"
    assert updated.skipped == 3
    update_call = next(
        c for c in calls if c["method"] == "PUT" and c["url"].endswith("/publish/demo-slug")
    )
    assert update_call["body"]["baseVersionId"] == "live-1"
    assert update_call["body"]["claimToken"] == "claim-token"


def test_publish_anonymous_finalize_retry_and_version_conflict(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("hi", encoding="utf-8")
    sleeps: list[float] = []
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.method == "POST" and request.url.path == "/api/v1/publish":
            assert "authorization" not in request.headers
            return httpx.Response(
                200,
                json={
                    "slug": "anon-slug",
                    "siteUrl": "https://anon-slug.here.now/",
                    "upload": {
                        "versionId": "v1",
                        "finalizeUrl": "https://here.now/api/v1/publish/anon-slug/finalize",
                        "uploads": [
                            {
                                "path": "index.html",
                                "url": "https://storage.test/index.html",
                                "headers": {"Content-Type": "text/html; charset=utf-8"},
                            }
                        ],
                    },
                },
            )
        if request.url.host == "storage.test":
            return httpx.Response(200)
        if request.url.path.endswith("/finalize"):
            attempts += 1
            if attempts == 1:
                return httpx.Response(
                    409,
                    json={
                        "error": "in flight",
                        "code": "finalize_in_flight",
                        "retry_after": 2,
                    },
                )
            return httpx.Response(200, json={"currentVersionId": "live-anon"})
        raise AssertionError(str(request.url))

    result = publish_site(
        site,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    assert result.auth_mode == "anonymous"
    assert result.persistence == "expires_24h"
    assert result.version_id == "live-anon"
    assert sleeps == [2.0]
    assert result.state_file is not None

    def conflict(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={
                "error": "site moved",
                "code": "version_conflict",
                "details": {"currentVersionId": "live-9"},
            },
        )

    with pytest.raises(HereNowError, match="overwrite"):
        publish_site(site, slug="anon-slug", transport=httpx.MockTransport(conflict))


def test_cli_web_build_and_publish_dry_run(tmp_path, monkeypatch):
    monkeypatch.delenv("HERENOW_API_KEY", raising=False)
    manifest = _manifest(tmp_path)
    out = tmp_path / "dist"
    built = runner.invoke(app, ["web", "build", str(manifest), "-o", str(out), "--json"])
    assert built.exit_code == 0, built.stdout + built.stderr
    payload = json.loads(built.stdout)
    assert payload["command"] == "web build"
    assert payload["data"]["sections"] == 2
    assert (out / "index.html").is_file()

    dry = runner.invoke(
        app,
        ["web", "publish", str(out), "--dry-run", "--slug", "demo", "--json"],
    )
    assert dry.exit_code == 0, dry.stdout + dry.stderr
    data = json.loads(dry.stdout)["data"]
    assert data["dry_run"] is True
    assert data["files"] == 3
    assert data["action"] == "update"
    assert data["slug"] == "demo"
    assert data["auth_mode"] == "anonymous"
