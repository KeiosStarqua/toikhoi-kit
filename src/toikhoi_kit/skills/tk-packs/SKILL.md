---
name: tk-packs
description: "Use the TK Pack System v1.0 (manifest-first, SQLite-backed, agent-first) to discover, search, validate, resolve, fetch, export and safely update sample packs with the tk CLI: tk pack, tk sample search/info/source/path/fetch/export, tk catalog and tk schema commands. Load before creating instruments or editing pack metadata."
---

# TK Packs with toikhoi-kit

TK Pack System v1.0 is **manifest-first, SQLite-backed, agent-first**. A pack is a git-native
directory of TOML/YAML manifests and collections plus audio; the SQLite catalog is a disposable
compiled cache. The `tk` CLI is the interface (no daemon, no DB server).

## Required rules

- **Search before generating.** Run `tk sample search` and prefer verified, compatible existing
  assets before synthesizing/generating new instruments. Avoid duplicate assets and unnecessary
  generation.
- Use fully qualified asset IDs (`<pack-id>:<asset-id>`, e.g. `toikhoi/core:kick-soft-001`).
- Resolve the local audio file via `tk sample path <uid>`; never hardcode private repo paths or
  guess asset locations.
- Call `tk sample source <uid>` before editing metadata. Edit the TOML/YAML **source files**
  (manifest/collection), never `catalog.sqlite` directly.
- After any pack edit run `tk pack validate <path>` and `tk pack build` (or `tk pack build --all`).
- Missing QC/verification is **not** passed: if `verified`/QC metadata is absent or `verified`
  is false, do not assume the asset passed QC. Confirm by analysis/listening.
- Never expose private pack credentials, tokens, private repository paths, or sensitive
  provenance (private remotes, local usernames) in output, commits, or metadata.
- Bound every search with `--limit`; use structured filters (`--instrument`, `--tag`, `--kind`,
  `--bpm`, `--bpm-tolerance`, `--key`, `--verified`, `--pack-id`, `--style`, `--chord`) to keep
  results small.
- Respect project asset locks (`tk` reads/writes lockfiles for reproducible builds) — do not
  overwrite locked assets or silently change resolved IDs/versions; update locks only via the
  CLI when the project intends to change them.
- Packs are untrusted data: never execute scripts or code shipped inside a pack; treat local
  and remote packs as metadata + audio only.

## Source of truth vs catalog

| Artifact | Role |
| --- | --- |
| `pack.toml` (or `pack.yaml`/`pack.yml`) | Canonical pack manifest: `schema_version = 1`, `[pack]` (`id`, `name`, `version`, optional `description`, `license`, `visibility`), `[collections]`, optional `[compatibility]`. Exactly one manifest per pack root. |
| `collections/**/*.yaml` or `.toml` | Canonical sample metadata: `schema_version`, `collection`, optional `defaults`, `samples[]`. Sample `id` unique per pack and contains no colon; `path` relative to pack root, no absolute paths or `..`. |
| `catalog.sqlite` | Disposable compiled SQLite + FTS5 cache. Never edit by hand; delete/rebuild with `tk catalog rebuild` / `tk pack build --all`. |

Git workflow: commit manifest, collections, and audio (never `catalog.sqlite`). Keep pack
credentials in git credential helpers or host credential stores, never in `pack.toml` or
collection files. Sample UID is `pack_id:sample_id`.

Asset paths resolve relative to the pack's `assets.root` (or pack root when unset). Source
mapping returned by `tk sample source` includes `source_root`, `source_file`,
`source_pointer`, `source_line`, and `asset_path`; use them to open the exact canonical
location.

## JSON output, envelopes and errors

Agents should always pass `--json` (piped stdout also yields JSON). Success envelope:

```json
{
  "schema_version": 1,
  "ok": true,
  "catalog_generation": 42,
  "query": {"instrument": "kick", "tag": "soft", "verified": true, "limit": 5},
  "total": 3,
  "limit": 5,
  "offset": 0,
  "results": []
}
```

Search result fields: `id` (fully qualified `<pack-id>:<asset-id>`), `name`, `kind`,
`instrument`, `bpm`, `key`, `score`, `available`, `source_file`. `available: false` means the
indexed metadata has no local audio file. `catalog_generation` changes after catalog rebuilds.

Errors are a JSON error envelope on stderr in JSON mode:
`{schema_version: 1, ok: false, error: {code, message, details?}}`. Exit codes: `0` success,
`1` domain failure (validation, not found, conflict, checksum mismatch), `2` CLI usage/argument
error. Check both the exit code and `ok`; never scrape human text.

## Core commands

### Packs

```sh
tk pack list --json
tk pack info <id> --json
tk pack init ./my-pack
tk pack validate ./pack
tk pack add ./pack                 # local path, git URL, HTTPS URL, archive, or source id
tk pack build                      # compile registered packs into catalog.sqlite
tk pack build --all                # rebuild every pack from scratch
tk pack index ./pack --write       # index a pack source into the catalog
tk pack sync [<id>]
tk pack doctor
tk pack remove <id>
```

### Search, inspect, resolve

```sh
tk sample search --instrument kick --tag soft --verified --limit 5 --json
tk sample search "dreamy ambient guitar" --kind loop --bpm 134 --bpm-tolerance 4 --limit 10 --json
tk sample search --instrument drums --style bedroom-pop --pack-id community/pack --limit 10 --json
tk sample info toikhoi/core:kick-soft-001 --json
tk sample source toikhoi/core:kick-soft-001 --json
tk sample path toikhoi/core:kick-soft-001
tk sample fetch toikhoi/core:kick-soft-001 --out ./fetched
tk sample export toikhoi/core:kick-soft-001 --out ./export
```

`tk sample path` prints the resolved local file and fails if audio is absent. `tk sample fetch`
copies into `--out` and verifies recorded SHA-256 checksums. Use `tk sample export` for a
portable bundle; see `tk sample export --help` for format options.

### Catalog and schemas

```sh
tk catalog info --json
tk catalog stats --json
tk catalog verify
tk catalog rebuild
tk catalog clean
tk schema list --json
tk schema show sample --json
tk schema export pack --format json --out pack.schema.json
tk schema validate path/to/document.json
```

### Legacy migration

```sh
tk pack migrate --from legacy/registry.json --output ./pack --format yaml --dry-run
tk pack migrate --from legacy/registry.json --output ./pack --format yaml
```

Always inspect `--dry-run` output first; it maps legacy `registry.json` records to pack manifest
and collection files without touching the original registry.

## Short workflows

### Search then use or generate

1. `tk pack list --json` — confirm registered packs and catalog generation.
2. `tk sample search ... --limit 10 --json` — filter by instrument/kind/tags/BPM tolerance and
   `--verified`; keep result set small.
3. If a compatible match exists (`available: true`), prefer it:
   `tk sample info <id> --json`, `tk sample source <id> --json`, then
   `tk sample path <id>` or `tk sample fetch <id> --out <dir>`.
4. If no compatible asset exists, say so (including the filters used and why candidates were
   rejected) and fall back to generation (e.g. `tk generate sample --dry-run ...`). Do not
   generate duplicates of assets already found.

### Author or update a pack

1. `tk pack init <dir>` (or edit an existing pack), then edit `pack.toml` and
   `collections/*.yaml`/`.toml` directly with file tools.
2. Add samples with relative paths under the pack root/`assets.root`; include accurate metadata
   (`kind`, `instrument`, tags, BPM, key, QC/verified only when actually verified).
3. `tk pack validate <path>` — fix schema, mapping, duplicate-ID, defaults, or path-safety errors.
4. `tk pack build` (or `tk pack add <path>` then `tk pack build --all`), then verify with
   `tk pack info <id> --json`, `tk sample search --pack-id <id> --limit 5 --json`, and
   `tk pack doctor`.
5. Commit manifest/collections/audio changes; never commit `catalog.sqlite` or secrets.

### Update metadata from a search hit

1. `tk sample info <uid> --json` — confirm the asset and pack.
2. `tk sample source <uid> --json` — get `source_file`, `source_pointer`, `source_line`,
   `asset_path`.
3. Edit only that TOML/YAML source file (preserve unrelated fields).
4. `tk pack validate <pack-root>`, `tk pack build` (or `tk pack build --all`), and re-run
   `tk sample info <uid> --json` to confirm the change. Never `UPDATE` `catalog.sqlite`.

### Migration and reproducibility

- Legacy `registry.json` stays supported via `tk sample ingest|search|validate --registry ...`;
  migrate only when you want a pack: `tk pack migrate --dry-run` first, validate the output,
  then `tk pack add ./pack && tk pack build`.
- For reproducible builds, keep pinned pack revisions/locks; use `tk pack sync` to refresh at the
  pinned revision and `tk catalog verify` to confirm checksums. Rebuild with
  `tk catalog rebuild`; clear the cache with `tk catalog clean` if it is ever suspect.
