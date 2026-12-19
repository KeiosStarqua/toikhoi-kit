"""Showcase site builder, bundled template and here.now client tests."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.web import (
    AudioTrack,
    HereNowError,
    HostedSite,
    HostedSiteList,
    PublishResult,
    SiteSection,
    add_release,
    add_section_audio,
    add_version,
    build_site,
    collect_site_files,
    list_sites,
    load_site_manifest,
    publish_site,
    release_identifier,
    save_site_manifest,
    site_releases,
    update_site,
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


def _studio_data(html: str) -> dict[str, Any]:
    match = re.search(r'<script id="studio-data" type="application/json">(.*?)</script>', html)
    assert match, "missing injected Studio Noir data"
    return json.loads(match.group(1))


def test_build_site_uses_bundled_template_and_copies_audio(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    out = tmp_path / "dist"
    result = build_site(manifest, source_dir=tmp_path, out_dir=out)
    assert result.sections == 2
    assert sorted(result.audio_files) == ["audio/v1-1-beat.wav", "audio/v1-2-final.wav"]
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'id="studio-data"' in html
    assert "prefers-reduced-motion" in html
    assert (out / "audio" / "v1-1-beat.wav").read_bytes() == b"RIFF-beat"
    data = _studio_data(html)
    release = data["releases"][0]
    assert data["site"]["brand"] == "ToiKhoi"
    assert data["site"]["brandMark"] == "T"
    assert data["site"]["footer"] == "Footer"
    assert '<html lang="vi"' in html
    assert "<title>Test &lt;Show&gt; — ToiKhoi</title>" in html
    assert release["title"] == "Test <Show>"
    assert release["artist"] == "ToiKhoi"
    versions = release["versions"]
    assert [version["title"] for version in versions] == ["Version One", "No audio"]
    assert versions[0]["audio"] == "audio/v1-2-final.wav"
    assert versions[0]["tracks"] == [
        {"kind": "beat", "label": "Beat", "audio": "audio/v1-1-beat.wav", "note": "WAV"},
        {"kind": "final", "label": "Final", "audio": "audio/v1-2-final.wav", "note": "WAV"},
    ]
    assert versions[0]["featured"] is True
    assert versions[0]["badge"] == "Live"
    assert versions[0]["chips"] == ["wav", "beat"]
    assert versions[1]["audio"] is None
    assert versions[1]["tracks"] == []
    assert versions[1]["emptyNote"] == "Coming soon"

    with pytest.raises(ValueError, match="already exists"):
        build_site(manifest, source_dir=tmp_path, out_dir=out)
    forced = build_site(manifest, source_dir=tmp_path, out_dir=out, force=True)
    assert forced.sections == 2


def test_build_site_serializes_release_metadata_and_artwork(tmp_path):
    (tmp_path / "v4.wav").write_bytes(b"RIFF-v4")
    (tmp_path / "cover.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8"
    )
    (tmp_path / "release.yaml").write_text(
        """
title: "Khám Phá"
subtitle: "A journey through sound."
artist: "ToiKhoi"
release_id: kham-pha
artwork: cover.svg
accent: "#739F8E"
release_type: "Single"
year: "2026"
bpm: 107
key: "F major"
story: "A release story."
credits:
  - role: "Vocal"
    name: "ToiKhoi"
lyrics:
  - text: "Những cánh chim"
    start_ms: 16760
    end_ms: 20340
notes:
  - title: "Bắt đầu từ vocal"
    date: "18.12.2026"
    body: "Vocal gốc được giữ nguyên."
links:
  - label: "GitHub"
    url: "https://example.test/toikhoi"
regions:
  - id: intro
    label: "Intro"
    start_sec: 0
    end_sec: 16.76
sections:
  - id: v4
    title: "Vocal integrated mix"
    subtitle: "Previous release"
    badge: "Previous release"
    changelog: ["Vocal-first mix"]
    loudness_lufs: -17.8
    audio:
      - label: "Final"
        file: "v4.wav"
        kind: "final"
        peaks: [0.2, 0.8, 0.4]
""".strip(),
        encoding="utf-8",
    )
    manifest = load_site_manifest(tmp_path / "release.yaml")
    out = tmp_path / "dist"
    result = build_site(manifest, source_dir=tmp_path, out_dir=out)
    assert result.audio_files == ["audio/v4-1-final.wav"]
    assert (out / "assets" / "artwork.svg").read_text(encoding="utf-8").startswith("<svg")
    data = _studio_data((out / "index.html").read_text(encoding="utf-8"))
    release = data["releases"][0]
    assert release["id"] == "kham-pha"
    assert release["artwork"] == "assets/artwork.svg"
    assert release["credits"] == [{"role": "Vocal", "name": "ToiKhoi"}]
    assert release["lyrics"][0]["startMs"] == 16760
    assert release["notes"][0]["date"] == "18.12.2026"
    assert release["links"][0]["url"] == "https://example.test/toikhoi"
    assert release["regions"][0]["endSec"] == 16.76
    version = release["versions"][0]
    assert version["id"] == "v4"
    assert version["changelog"] == ["Vocal-first mix"]
    assert version["loudnessLufs"] == -17.8
    assert version["peaks"] == [0.2, 0.8, 0.4]
    assert version["audio"] == "audio/v4-1-final.wav"
    assert version["tracks"] == [
        {
            "kind": "final",
            "label": "Final",
            "audio": "audio/v4-1-final.wav",
            "peaks": [0.2, 0.8, 0.4],
        }
    ]


def test_build_site_selects_first_track_without_final_and_supports_url_tracks(tmp_path):
    (tmp_path / "beat.wav").write_bytes(b"RIFF-beat")
    (tmp_path / "acoustic.wav").write_bytes(b"RIFF-acoustic")
    manifest_path = tmp_path / "site.yaml"
    manifest_path.write_text(
        """
title: "Tracks"
sections:
  - id: v1
    title: "One"
    audio:
      - label: "Beat"
        file: "beat.wav"
        kind: "beat"
      - label: "Acoustic"
        file: "acoustic.wav"
        kind: "acoustic"
  - id: v2
    title: "Two"
    empty_note: "Missing file is skipped"
    audio:
      - label: "URL only"
        url: "https://example.test/live.mp3"
        kind: "final"
""".strip(),
        encoding="utf-8",
    )
    out = tmp_path / "dist"
    build_site(load_site_manifest(manifest_path), source_dir=tmp_path, out_dir=out)
    data = _studio_data((out / "index.html").read_text(encoding="utf-8"))
    versions = data["releases"][0]["versions"]
    assert versions[0]["audio"] == "audio/v1-1-beat.wav"
    assert [track["kind"] for track in versions[0]["tracks"]] == ["beat", "acoustic"]
    assert versions[1]["audio"] == "https://example.test/live.mp3"
    assert versions[1]["tracks"][0]["audio"] == "https://example.test/live.mp3"


def test_build_site_applies_site_branding_and_custom_css(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"RIFF-a")
    (tmp_path / "theme.css").write_text(":root { --accent: #ff0000; }\n", encoding="utf-8")
    (tmp_path / "custom.yaml").write_text(
        """
title: "Album"
brand: "Minh Anh"
brand_mark: "MA"
eyebrow: "Indie"
subtitle: "Âm nhạc riêng"
about: "Bio text"
about_note: "Note text"
highlights: ["Indie", "2026"]
accent: "#112233"
footer: "© Minh Anh"
lang: "en"
custom_css: "theme.css"
sections:
  - id: v1
    title: "Demo"
    audio:
      - label: "Final"
        file: "a.wav"
""".strip(),
        encoding="utf-8",
    )
    manifest = load_site_manifest(tmp_path / "custom.yaml")
    out = tmp_path / "dist"
    build_site(manifest, source_dir=tmp_path, out_dir=out)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en"' in html
    assert "<title>Album — Minh Anh</title>" in html
    assert '<style id="site-custom-css">' in html
    assert "--accent: #ff0000" in html
    data = _studio_data(html)
    assert data["site"] == {
        "title": "Album",
        "brand": "Minh Anh",
        "brandMark": "MA",
        "accent": "#112233",
        "lang": "en",
        "eyebrow": "Indie",
        "subtitle": "Âm nhạc riêng",
        "about": "Bio text",
        "aboutNote": "Note text",
        "highlights": ["Indie", "2026"],
        "footer": "© Minh Anh",
    }
    assert data["releases"][0]["accent"] == "#112233"

    (tmp_path / "theme.css").unlink()
    with pytest.raises(FileNotFoundError, match="custom css file not found"):
        build_site(manifest, source_dir=tmp_path, out_dir=out, force=True)


def test_update_site_survives_release_conversion(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    updated = update_site(
        manifest,
        {
            "brand": "Minh Anh",
            "brand_mark": "MA",
            "about": "Bio",
            "about_note": "Note",
            "highlights": ["Indie"],
            "accent": "#112233",
            "custom_css": "theme.css",
        },
    )
    assert updated.brand == "Minh Anh"
    (tmp_path / "new.wav").write_bytes(b"RIFF-new")
    multi = add_release(updated, release_id="new", title="New", artist="Minh Anh")
    assert multi.brand == "Minh Anh"
    assert multi.brand_mark == "MA"
    assert multi.about == "Bio"
    assert multi.about_note == "Note"
    assert multi.highlights == ["Indie"]
    assert multi.accent == "#112233"
    assert multi.custom_css == "theme.css"
    reloaded = load_site_manifest(save_site_manifest(multi, tmp_path / "multi.yaml"))
    assert reloaded.brand == "Minh Anh"
    assert reloaded.highlights == ["Indie"]
    with pytest.raises(ValueError, match="unknown site field"):
        update_site(updated, {"sections": []})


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


def test_add_section_audio_creates_and_extends_sections(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    track = AudioTrack(label="Final", file="final.wav", kind="final")
    added = add_section_audio(
        manifest,
        section_id="v8",
        title="Version Eight",
        tracks=[track],
    )
    assert [section.id for section in added.sections] == ["v1", "v2", "v8"]
    assert added.sections[-1].title == "Version Eight"
    assert added.sections[-1].audio == [track]

    extended = add_section_audio(
        added,
        section_id="v8",
        tracks=[AudioTrack(label="Beat", file="beat.wav")],
    )
    assert [item.label for item in extended.sections[-1].audio] == ["Final", "Beat"]

    saved = save_site_manifest(added, tmp_path / "saved.yaml")
    reloaded = load_site_manifest(saved)
    assert [section.id for section in reloaded.sections] == ["v1", "v2", "v8"]
    assert reloaded.sections[-1].audio[0].kind == "final"

    with pytest.raises(ValueError, match="new; pass a title"):
        add_section_audio(manifest, section_id="v9", tracks=[track])


def test_cli_web_add_audio_updates_manifest_and_republishes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "v8-beat.wav").write_bytes(b"RIFF-v8-beat")
    (tmp_path / "v8-final.wav").write_bytes(b"RIFF-v8-final")
    manifest = _manifest(tmp_path)
    site_dir = tmp_path / "site"
    build_site(load_site_manifest(manifest), source_dir=tmp_path, out_dir=site_dir)
    state = site_dir / ".herenow"
    state.mkdir()
    (state / "state.json").write_text(
        json.dumps({"publishes": {"demo-slug": {"versionId": "ver-1"}}}),
        encoding="utf-8",
    )
    published: list[dict[str, Any]] = []

    def fake_publish(site, *, slug=None, **kwargs):
        published.append({"site": str(site), "slug": slug, **kwargs})
        return PublishResult(
            site_url="https://demo-slug.herenow.com/",
            slug=slug or "demo-slug",
            action="update",
            auth_mode="authenticated",
            persistence="permanent",
            version_id="ver-2",
            files=4,
            skipped=3,
        )

    monkeypatch.setattr("toikhoi_kit.web.herenow.publish_site", fake_publish)
    dry = runner.invoke(
        app,
        [
            "web",
            "add-audio",
            str(manifest),
            "--section-id",
            "v8",
            "--title",
            "Version Eight",
            "--audio",
            "Beat=v8-beat.wav",
            "--audio",
            "final:Final=v8-final.wav",
            "--dry-run",
            "--json",
        ],
    )
    assert dry.exit_code == 0, dry.stdout + dry.stderr
    dry_data = json.loads(dry.stdout)["data"]
    assert dry_data["dry_run"] is True
    assert dry_data["slug"] == "demo-slug"
    assert [track["kind"] for track in dry_data["tracks"]] == ["beat", "final"]
    assert "v8" not in manifest.read_text(encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "web",
            "add-audio",
            str(manifest),
            "--section-id",
            "v8",
            "--title",
            "Version Eight",
            "--audio",
            "Beat=v8-beat.wav",
            "--audio",
            "final:Final=v8-final.wav",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)["data"]
    assert payload["action"] == "update"
    assert payload["slug"] == "demo-slug"
    assert payload["sections"] == 3
    assert "audio/v8-1-beat.wav" in payload["audio_files"]
    assert "audio/v8-2-final.wav" in payload["audio_files"]
    reloaded = load_site_manifest(manifest)
    assert reloaded.sections[-1].id == "v8"
    assert [track.kind for track in reloaded.sections[-1].audio] == ["beat", "final"]
    assert (site_dir / "audio" / "v8-2-final.wav").read_bytes() == b"RIFF-v8-final"
    assert published[0]["slug"] == "demo-slug"
    assert Path(published[0]["site"]) == site_dir.resolve()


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


def test_multi_release_manifest_and_versions(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    (tmp_path / "v2.wav").write_bytes(b"RIFF-v2")
    (tmp_path / "cover2.svg").write_text("<svg/>", encoding="utf-8")

    updated = add_release(
        manifest,
        release_id="loi-hua",
        title="Lời Hứa Ban Mai",
        year="2026",
        artwork="cover2.svg",
    )
    updated = add_version(
        updated,
        release_id="loi-hua",
        version=SiteSection(
            id="v1",
            title="Demo",
            changelog=["First cut"],
            audio=[AudioTrack(label="Final", file="v2.wav", kind="final")],
        ),
        featured=True,
    )
    saved = save_site_manifest(updated, tmp_path / "multi.yaml")
    reloaded = load_site_manifest(saved)
    assert [release_identifier(release) for release in site_releases(reloaded)] == [
        "test-show",
        "loi-hua",
    ]

    out = tmp_path / "dist"
    result = build_site(reloaded, source_dir=tmp_path, out_dir=out)
    assert result.sections == 3
    data = _studio_data((out / "index.html").read_text(encoding="utf-8"))
    assert [release["id"] for release in data["releases"]] == ["test-show", "loi-hua"]
    first, second = data["releases"]
    assert first["versions"][0]["audio"] == "audio/test-show-v1-2-final.wav"
    assert second["artwork"] == "assets/loi-hua-artwork.svg"
    assert second["versions"][0]["audio"] == "audio/loi-hua-v1-1-final.wav"
    assert second["versions"][0]["featured"] is True
    assert second["versions"][0]["changelog"] == ["First cut"]
    assert (out / "audio" / "loi-hua-v1-1-final.wav").read_bytes() == b"RIFF-v2"

    with pytest.raises(ValueError, match="already exists"):
        add_release(reloaded, release_id="loi-hua", title="Duplicate")
    with pytest.raises(ValueError, match="version already exists"):
        add_version(
            reloaded,
            release_id="loi-hua",
            version=SiteSection(id="v1", title="Duplicate"),
        )
    with pytest.raises(ValueError, match="release not found"):
        add_version(
            reloaded,
            release_id="missing",
            version=SiteSection(id="v2", title="Missing"),
        )


def test_add_version_to_legacy_release(tmp_path):
    manifest = load_site_manifest(_manifest(tmp_path))
    updated = add_version(
        manifest,
        release_id="test-show",
        version=SiteSection(id="v3", title="Alt mix", subtitle="New"),
        featured=True,
    )
    assert [section.id for section in updated.sections] == ["v1", "v2", "v3"]
    assert updated.sections[0].featured is False
    assert updated.sections[2].featured is True
    assert updated.releases == []


def test_cli_web_release_and_version_add_rebuilds_site(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERENOW_API_KEY", raising=False)
    manifest = _manifest(tmp_path)
    site_dir = tmp_path / "site"
    build_site(load_site_manifest(manifest), source_dir=tmp_path, out_dir=site_dir)
    (tmp_path / "new.wav").write_bytes(b"RIFF-new")

    dry = runner.invoke(
        app,
        [
            "web",
            "release",
            "add",
            str(manifest),
            "loi-hua",
            "--title",
            "Lời Hứa Ban Mai",
            "--artist",
            "ToiKhoi",
            "--year",
            "2026",
            "--dry-run",
            "--json",
        ],
    )
    assert dry.exit_code == 0, dry.stdout + dry.stderr
    dry_data = json.loads(dry.stdout)["data"]
    assert dry_data["dry_run"] is True
    assert dry_data["release_id"] == "loi-hua"
    assert "loi-hua" not in manifest.read_text(encoding="utf-8")

    added = runner.invoke(
        app,
        [
            "web",
            "release",
            "add",
            str(manifest),
            "loi-hua",
            "--title",
            "Lời Hứa Ban Mai",
            "--artist",
            "ToiKhoi",
            "--year",
            "2026",
            "--json",
        ],
    )
    assert added.exit_code == 0, added.stdout + added.stderr
    added_data = json.loads(added.stdout)["data"]
    assert added_data["releases"] == 2
    assert added_data["rebuilt"] is True
    reloaded = load_site_manifest(manifest)
    assert [release_identifier(release) for release in reloaded.releases] == [
        "test-show",
        "loi-hua",
    ]

    version = runner.invoke(
        app,
        [
            "web",
            "version",
            "add",
            str(manifest),
            "loi-hua",
            "v1",
            "--title",
            "Demo",
            "--audio",
            "Final=new.wav",
            "--featured",
            "--changelog",
            "First cut",
            "--loudness-lufs=-17.5",
            "--json",
        ],
    )
    assert version.exit_code == 0, version.stdout + version.stderr
    version_data = json.loads(version.stdout)["data"]
    assert version_data["release_id"] == "loi-hua"
    assert version_data["version_id"] == "v1"
    assert version_data["sections"] == 3
    assert "audio/loi-hua-v1-1-final.wav" in version_data["audio_files"]
    assert (site_dir / "audio" / "loi-hua-v1-1-final.wav").read_bytes() == b"RIFF-new"

    data = _studio_data((site_dir / "index.html").read_text(encoding="utf-8"))
    assert [release["id"] for release in data["releases"]] == ["test-show", "loi-hua"]
    new_version = data["releases"][1]["versions"][0]
    assert new_version["title"] == "Demo"
    assert new_version["featured"] is True
    assert new_version["changelog"] == ["First cut"]
    assert new_version["loudnessLufs"] == -17.5


def test_cli_web_site_set_updates_manifest_and_rebuilds(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manifest = _manifest(tmp_path)
    site_dir = tmp_path / "site"
    build_site(load_site_manifest(manifest), source_dir=tmp_path, out_dir=site_dir)
    (tmp_path / "theme.css").write_text(":root { --accent: #c26d5b; }\n", encoding="utf-8")

    dry = runner.invoke(
        app,
        [
            "web",
            "site",
            "set",
            str(manifest),
            "--brand",
            "Minh Anh",
            "--brand-mark",
            "MA",
            "--highlight",
            "Indie",
            "--highlight",
            "2026",
            "--css",
            "theme.css",
            "--dry-run",
            "--json",
        ],
    )
    assert dry.exit_code == 0, dry.stdout + dry.stderr
    dry_data = json.loads(dry.stdout)["data"]
    assert dry_data["dry_run"] is True
    assert dry_data["changes"]["brand"] == "Minh Anh"
    assert dry_data["changes"]["highlights"] == ["Indie", "2026"]
    assert dry_data["changes"]["custom_css"] == "theme.css"
    assert load_site_manifest(manifest).brand is None

    result = runner.invoke(
        app,
        [
            "web",
            "site",
            "set",
            str(manifest),
            "--brand",
            "Minh Anh",
            "--brand-mark",
            "MA",
            "--eyebrow",
            "Indie",
            "--subtitle",
            "Âm nhạc riêng",
            "--about",
            "Bio text",
            "--about-note",
            "Note text",
            "--highlight",
            "Indie",
            "--accent",
            "#112233",
            "--footer",
            "© Minh Anh",
            "--lang",
            "en",
            "--css",
            "theme.css",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)["data"]
    assert payload["rebuilt"] is True
    assert payload["changes"]["lang"] == "en"
    saved = load_site_manifest(manifest)
    assert saved.brand == "Minh Anh"
    assert saved.brand_mark == "MA"
    assert saved.about == "Bio text"
    assert saved.about_note == "Note text"
    assert saved.highlights == ["Indie"]
    assert saved.custom_css == "theme.css"
    html = (site_dir / "index.html").read_text(encoding="utf-8")
    data = _studio_data(html)
    assert data["site"]["brand"] == "Minh Anh"
    assert data["site"]["brandMark"] == "MA"
    assert data["site"]["lang"] == "en"
    assert "--accent: #c26d5b" in html
    assert "<title>Test &lt;Show&gt; — Minh Anh</title>" in html

    cleared = runner.invoke(app, ["web", "site", "set", str(manifest), "--brand", "", "--json"])
    assert cleared.exit_code == 0, cleared.stdout + cleared.stderr
    assert load_site_manifest(manifest).brand is None


def test_list_sites_parses_pagination_and_account_params():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        assert request.headers["x-herenow-client"] == "toikhoi-kit"
        if request.url.path == "/api/v1/domains":
            return httpx.Response(
                200,
                json={
                    "domains": [
                        {
                            "domain": "here.taquangkhoi.com",
                            "status": "active",
                            "mounts": [
                                {"mount_path": "tma", "slug": "kham-pha"},
                                {"mount_path": "", "slug": "demo-two"},
                            ],
                        }
                    ]
                },
            )
        if request.url.path == "/api/v1/publish/kham-pha/primary-domain":
            return httpx.Response(
                200,
                json={
                    "primary": {
                        "domain": "here.taquangkhoi.com",
                        "mount_path": "tma",
                        "url": "https://here.taquangkhoi.com/tma/",
                    }
                },
            )
        if request.url.path == "/api/v1/publish/demo-two/primary-domain":
            return httpx.Response(200, json={"primary": None})
        calls.append(request)
        cursor = request.url.params.get("cursor")
        if cursor is None:
            return httpx.Response(
                200,
                json={
                    "publishes": [
                        {
                            "slug": "kham-pha",
                            "siteUrl": "https://kham-pha.here.now/",
                            "updatedAt": "2026-12-19T05:00:00.000Z",
                            "expiresAt": None,
                            "status": "active",
                            "currentVersionId": "ver-1",
                            "pendingVersionId": None,
                            "folder": {"id": "f1", "name": "Music"},
                        },
                        {
                            "slug": "demo-two",
                            "siteUrl": "https://demo-two.here.now/",
                            "updatedAt": "2026-12-18T05:00:00.000Z",
                            "expiresAt": None,
                            "status": "active",
                            "currentVersionId": None,
                            "pendingVersionId": None,
                            "folder": None,
                            "displayName": "Demo Two",
                            "primaryUrl": "https://demo.acme.here.now/",
                            "ownership": "workspace",
                            "workspace": {"displayName": "Acme", "subdomain": "acme"},
                        },
                    ],
                    "nextCursor": "cur-2",
                },
            )
        assert cursor == "cur-2"
        return httpx.Response(
            200,
            json={
                "publishes": [
                    {
                        "slug": "third-site",
                        "siteUrl": "https://third-site.here.now/",
                        "updatedAt": "2026-12-17T05:00:00.000Z",
                        "expiresAt": "2026-12-20T05:00:00.000Z",
                        "status": "active",
                        "currentVersionId": "ver-9",
                        "pendingVersionId": "ver-10",
                        "folder": {"id": "f2", "name": "Archive"},
                    }
                ],
                "nextCursor": None,
            },
        )

    result = list_sites(
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        scope_all=False,
        folder="Music",
        limit=2,
        all_pages=True,
    )
    assert [site.slug for site in result.sites] == ["kham-pha", "demo-two", "third-site"]
    assert result.next_cursor is None
    assert result.sites[0].folder_name == "Music"
    assert result.sites[0].primary_url == "https://here.taquangkhoi.com/tma/"
    assert result.sites[0].custom_urls == ["https://here.taquangkhoi.com/tma/"]
    assert result.sites[1].display_name == "Demo Two"
    assert result.sites[1].ownership == "workspace"
    assert result.sites[1].workspace_subdomain == "acme"
    assert result.sites[1].custom_urls == ["https://here.taquangkhoi.com/"]
    assert result.sites[2].pending_version_id == "ver-10"
    assert result.sites[2].expires_at == "2026-12-20T05:00:00.000Z"
    assert [call.url.params.get("cursor") for call in calls] == [None, "cur-2"]
    assert all(call.url.params.get("folder") == "Music" for call in calls)
    assert all(call.url.params.get("limit") == "2" for call in calls)

    # scope=all cannot be combined with folder or workspace account selector
    with pytest.raises(ValueError, match="scope_all"):
        list_sites(
            api_key="test-key",
            scope_all=True,
            account="acme",
            transport=httpx.MockTransport(handler),
        )
    # missing API key is rejected before any HTTP request
    with pytest.raises(HereNowError, match="API key"):
        list_sites(transport=httpx.MockTransport(handler))


def test_cli_web_list_outputs_sites(tmp_path, monkeypatch):
    from toikhoi_kit.web import herenow as herenow_module

    sites = HostedSiteList(
        sites=[
            HostedSite(
                slug="kham-pha",
                site_url="https://kham-pha.here.now/",
                status="active",
                folder_name="Music",
                display_name="Khám Phá",
                current_version_id="ver-1",
                primary_url="https://here.taquangkhoi.com/tma/",
                custom_urls=["https://here.taquangkhoi.com/tma/"],
            ),
            HostedSite(
                slug="second",
                site_url="https://second.here.now/",
                status="active",
            ),
        ],
        auth_mode="authenticated",
        base_url="https://here.now",
    )

    def fake_list_sites(**kwargs: Any) -> HostedSiteList:
        assert kwargs["folder"] == "Music"
        assert kwargs["scope_all"] is False
        return sites

    monkeypatch.setattr(herenow_module, "list_sites", fake_list_sites)
    result = runner.invoke(
        app,
        ["web", "list", "--folder", "Music", "--json"],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["command"] == "web list"
    data = payload["data"]
    assert data["count"] == 2
    assert [site["slug"] for site in data["sites"]] == ["kham-pha", "second"]
    assert data["sites"][0]["folder_name"] == "Music"
    assert data["sites"][0]["site_url"] == "https://kham-pha.here.now/"
    assert data["sites"][0]["primary_url"] == "https://here.taquangkhoi.com/tma/"
    assert data["sites"][0]["custom_urls"] == ["https://here.taquangkhoi.com/tma/"]
