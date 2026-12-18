# TK Pack System v1.0

## Architecture and storage

- **Canonical source of truth:** a pack is git-native TOML/YAML: one manifest (`pack.toml`,
  `pack.yaml`, or `pack.yml`) plus collection files under `collections/`. Humans and agents edit
  these files; they diff cleanly and work offline.
- **Compiled catalog:** `catalog.sqlite` in the cache directory is a disposable SQLite database
  with FTS5 search. Delete it and rebuild; never hand-edit it.
- **Interface:** the `tk` CLI. No daemon and no database server.
- **Untrusted data:** packs are metadata and assets, never executed code. Public and private
  packs share the same schema; `visibility` is discovery metadata, not access control.

## Manifest

Exactly one manifest sits at the pack root:

```toml
schema_version = 1

[pack]
id = "toikhoi/core"
name = "Core Samples"
version = "1.0.0"
description = "Optional summary"
authors = ["Example Author"]
license = "CC0-1.0"          # required
visibility = "private"       # public | private, default private
keywords = ["drums", "loops"]

[compatibility]
kit = ">=0.1"                # optional version specifier

[collections]
include = ["collections/**/*.yaml", "collections/**/*.yml"]
exclude = ["collections/**/_*.yaml"]   # optional

[assets]
root = "."                   # relative to pack root, default "."

[build]
strict = true                # default true
verify_hashes = false        # default false

[extensions]                 # optional namespaced serializable data
```

- Required: `schema_version = 1`, `[pack]` (`id`, `name`, `version`, `license`), and
  `[collections].include` (non-empty list of relative globs).
- `pack.id` is lowercase `namespace/pack-name` (`^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$`),
  stable, and never contains a colon. Pack IDs are globally unique in the catalog; registering
  the same ID from a different source is a conflict until the old pack is removed.
- Keys are strict at manifest, `[pack]`, `[compatibility]`, `[collections]`, `[assets]`,
  `[build]`, and collection metadata levels; unknown keys are rejected. `[extensions]` is open
  for namespaced data.

## Collections and defaults

Collections are discovered by expanding `[collections].include` globs relative to the pack root
and removing `[collections].exclude` matches. Collection files live under `collections/`;
manifest/collection references and glob matches must stay inside the pack root.

```yaml
schema_version: 1
collection:
  id: drums.kicks             # required, pack-local
  name: Drum One-Shots        # optional
  description: Optional text  # optional

defaults:                     # optional
  kind: one-shot
  tags: [synthetic]
  quality: {status: unknown}

assets:                       # list of asset entries (not "samples")
  - id: soft-kick-01
    name: Soft Kick 01
    path: drums/soft-kick-01.wav
    tags: [kick, soft]
```

- Top-level keys are strict: `schema_version`, `collection` (`id` required; `name`,
  `description` optional), optional `defaults`, and `assets`. `collection.id` matches
  `^[A-Za-z0-9][A-Za-z0-9._-]*$` (e.g. `drums.kicks`).
- Defaults merge into every asset with these rules:
  - explicit asset values override defaults;
  - arrays replace the inherited array;
  - objects merge recursively (e.g. `quality.status` overrides while other `quality` keys merge);
  - an explicit `null` in an asset clears the inherited nullable field;
  - `id` and `path` cannot be inherited or defined in `defaults` (rejected).
- After merge every asset must satisfy the asset contract (`id`, `name`, `path`, `kind`
  required). Asset IDs are unique within the pack.

## Assets

An asset is one sample/reference record. Schema name `sample` is the asset schema.

- Required: `id` (no colon), `name`, `path`, `kind`.
- `kind`: `one-shot`, `loop`, `phrase`, `stem`, `texture`, `fx`, `midi`, `pattern`,
  `impulse-response`, `preset`.
- Optional fields and nested objects:
  - `instrument`, `category`, `description`, `tags` (list of strings).
  - `music`: `bpm` (> 0), `key`, `chord`, `bars` (> 0), `time_signature`, `root_note`,
    `midi_note` (0..127), `tuning_hz` (> 0).
  - `audio`: `format`, `codec`, `sample_rate`, `channels`, `bit_depth`, `frames`, `duration`,
    `peak_dbfs`, `rms_dbfs`, `lufs`, `dc_offset`, `sha256`.
  - `loop`: `enabled`, `start_frame`, `end_frame`, `crossfade_ms`, `seamless`.
  - `quality`: `status` (`unknown` | `raw` | `processed` | `verified` | `rejected`),
    `qc_passed`, `score`, `checks`, `analysis`. Missing QC is never treated as passed.
  - `provenance`: `type`, `provider`, `model`, `parent_assets` (fully qualified asset IDs),
    `processing`.
  - `rights`: `license`, `redistribution`.
  - `reuse_notes`, and `extensions` (namespaced, serializable data).
- Unknown legacy top-level asset keys are preserved in catalog `metadata_json`; nested
  structured objects are strict except `extensions` and `quality.analysis`.
- UID: fully qualified `pack-id:asset-id`.
- Source navigation fields `source_file` (collection path relative to pack root),
  `source_pointer` (JSON Pointer, e.g. `/assets/0`), and `source_line` (1-based) are recorded by
  the compiler for `tk sample info`/`source`; they are not authored in collection files.

## Asset paths and `assets.root`

- `path` is relative to `<pack root>/<assets.root>` (default pack root). Asset paths must be
  relative, contain no `..` traversal, and resolve inside the pack root; absolute paths and
  symlinks resolving outside the pack root are rejected.
- `assets.root` must be a relative path inside the pack root. For legacy migrations,
  `assets.root` may point at a directory holding linked/copied legacy audio inside the pack root
  (for example `assets: {root: "audio"}`); containment is enforced after resolving links.
- Present audio files have SHA-256 checksums in `audio.sha256`/catalog; `verify_hashes = true`
  checks them during build, and fetch/verify/sync check recorded hashes.

## Catalog (SQLite)

- Tables: `packs`, `collections`, `assets`, `tags`, `asset_tags`, `source_files`, `build_state`,
  `assets_fts` (FTS5), `asset_relations`.
- Connection pragmas: WAL, `foreign_keys = ON`, `synchronous = NORMAL`, `busy_timeout`.
- `catalog_generation` increments on each successful compile and is returned in JSON responses.
- Compilation is atomic: build into a new database and swap on success, preserving the last valid
  catalog on failure.
- Incremental builds reuse cached results unless any of source path, size, `mtime_ns`, SHA-256,
  schema version, or compiler version changed.
- Freshness modes: `auto` recompiles stale packs before reads; `strict` fails with a
  `stale_catalog` error instead of reading stale data; `manual` requires explicit `tk pack build`.
- Missing asset files do not block metadata indexing; they are marked unavailable and reported by
  `doctor`/`verify`.

## Configuration and directories

`packs.toml`:

```toml
schema_version = 1
freshness = "auto"           # auto | strict | manual

[[packs]]
id = "example/sample-pack"
source = "examples/sample-pack"
source_type = "local"        # local | git | http
revision = "main"            # optional git ref/commit
enabled = true
priority = 0                 # orders packs and match tie-breaks; default 0
```

- Config dir: `$TOIKHOI_KIT_CONFIG_DIR` if set, else
  `${XDG_CONFIG_HOME:-~/.config}/toikhoi-kit` (`packs.toml`).
- Share dir: `${XDG_DATA_HOME:-~/.local/share}/toikhoi-kit` — managed local pack checkouts.
- Cache dir: `$TOIKHOI_KIT_CACHE_DIR` if set, else
  `${XDG_CACHE_HOME:-~/.cache}/toikhoi-kit` — disposable `catalog.sqlite` and build caches.
- Env overrides win over XDG defaults.

## Search and musical intelligence

`SearchQuery` filters: `text`, `pack_ids`, `collection_ids`, `kind`, `instrument`, `category`,
`bpm` plus tolerance, `key`, `chord`, `tags`, `verified`, `qc_passed`, `loopable`, `available`,
`limit` (default 20), `offset` (default 0).

- `text` is safe plain-text FTS5 (no raw FTS operators); all SQL is parameterized.
- Ranking is deterministic with `match_reasons`; ordering is stable (score, pack priority, UID).
- `available` filters to assets whose local file exists; `verified`/`qc_passed` never treat
  missing QC as passed.

`search` JSON response:

```json
{
  "schema_version": 1,
  "ok": true,
  "catalog_generation": 42,
  "query": {"text": "kick", "limit": 20, "offset": 0},
  "total": 1,
  "limit": 20,
  "offset": 0,
  "results": [
    {
      "uid": "example/sample-pack:soft-bedroom-kick-01",
      "pack_id": "example/sample-pack",
      "collection_id": "drums.kicks",
      "asset": {"id": "soft-bedroom-kick-01", "name": "Soft Bedroom Kick 01"},
      "source": {
        "source_file": "collections/drums/kicks.yaml",
        "source_pointer": "/assets/0",
        "source_line": 20
      },
      "available": false,
      "match_reasons": ["tag:kick"]
    }
  ]
}
```

Musical intelligence in search/recommendations:

- BPM: exact, tolerance, half-time, double-time, and estimated time-stretch candidates.
- Harmony: exact, enharmonic, relative major/minor, chord tones, and transposition candidates.
- These are ranked recommendations, not guarantees; each carries `match_reasons`. Bounded fuzzy
  matching is optional and only used when requested.

## CLI

Global output modes: human by default on a TTY; piped stdout defaults to machine-readable JSON;
`--json` / `--human` force a mode; `--quiet` prints minimal values; `--verbose` sends diagnostics
to stderr. JSON errors use the error envelope below.

### Pack commands

| Command | Behavior |
| --- | --- |
| `tk pack init <dir>` | Scaffold manifest, `collections/`, and asset layout. |
| `tk pack add <path-or-source>` | Register local, Git, or HTTP source; validate manifest; conflict if ID exists from another source. |
| `tk pack remove <id>` | Unregister and drop cached source and catalog entries. |
| `tk pack enable <id>` / `tk pack disable <id>` | Toggle `enabled` in `packs.toml`. |
| `tk pack list` | List registered packs (id, version, visibility, source, enabled/status). |
| `tk pack info <id>` | Manifest details, collections, counts, compatibility, source. |
| `tk pack path <id>` | Print local source/checkout path for a registered pack. |
| `tk pack validate <path>` | Validate manifest, globs, collection keys, IDs, defaults rules, schema, and path containment; missing audio is a warning. |
| `tk pack scan <path>` | Read-only scan of files under `assets.root` versus declared assets. |
| `tk pack index <path>` | Write discovered metadata/hashes into collection source TOML/YAML (never SQLite). |
| `tk pack build [--all] [--force]` | Compile into `catalog.sqlite`; `--all` all packs, `--force` ignores incremental state. |
| `tk pack sync [<id>]` | Refresh remote sources at pinned revision, verify hashes, rebuild affected packs. |
| `tk pack status` | Catalog generation, freshness mode, enabled packs, stale/missing state. |
| `tk pack doctor` | Diagnose config, catalog, sources, checksums, missing audio, broken references. |
| `tk pack migrate --from <registry.json> --output <dir> --format yaml [--dry-run]` | Convert legacy registry to pack source; `--dry-run` writes nothing. |

### Catalog commands

| Command | Behavior |
| --- | --- |
| `tk catalog info` | Catalog path, generation, counts, freshness. |
| `tk catalog stats` | Counts by pack, collection, kind, quality status, availability. |
| `tk catalog path` | Print `catalog.sqlite` path. |
| `tk catalog verify` | SQLite integrity, foreign keys, FTS5 and count consistency. |
| `tk catalog rebuild` | Atomic full rebuild from registered packs. |
| `tk catalog clean` | Remove catalog and disposable caches; keeps config and managed sources. |
| `tk catalog doctor` | Diagnose catalog health and rebuild guidance. |

### Sample commands

| Command | Behavior |
| --- | --- |
| `tk sample list` | List assets with pack/collection/filter options (no text ranking). |
| `tk sample search [filters] --limit N --json` | SearchQuery search; JSON includes `uid`, `match_reasons`, envelope. |
| `tk sample info <uid>` | Full merged metadata, pack, collection, source fields, checksum. |
| `tk sample source <uid>` | Source file, pointer, and line from catalog. |
| `tk sample path <uid>` | Resolved local file path; error if unavailable. |
| `tk sample fetch <uid> --out <dir>` | Copy asset file into `<dir>`, verifying SHA-256 when recorded. |
| `tk sample play <uid>` | Local playback; fails clearly when playback is unavailable/headless. |
| `tk sample export <uid>` | Export asset metadata/record (JSON/YAML); never includes credentials. |
| `tk sample verify <uid\|--all>` | Check file presence and SHA-256 against recorded hashes. |
| `tk sample analyze <uid>` | Report computed audio metrics (BPM, key, loudness, peaks, etc.); non-mutating. |
| `tk sample qc <uid\|--all>` | Run quality checks and report pass/fail; non-mutating; missing QC is not passed. |
| `tk sample recommend` | Rank candidates by BPM/key/chord/tag context with reasons; recommendations only. |

### Schema commands

`tk schema list`; `tk schema show <pack|collection|sample>`; `tk schema export <name> --format json`;
`tk schema validate <path>` (validates JSON/TOML/YAML source against its schema). Schemas are
JSON Schema draft 2020-12; `sample` is the asset schema.

## Pack source adapters and security

- **Local:** directory containing the manifest; no network.
- **Git:** clone/fetch at `revision`; resolve refs to commits; use git credential helpers.
- **HTTP:** HTTPS URL to a pack archive (tar/zip); safe extraction rejects path traversal, absolute
  paths, symlink escapes, and enforces size limits; verify checksums where available.
- Never execute scripts or code shipped in a pack; presets/patterns are inert data.
- Reject traversal/absolute paths for manifest collection refs, include/exclude globs, asset paths,
  and `assets.root` containment.
- Record SHA-256 hashes of sources and asset files; verify on fetch/sync/verify and when
  `build.verify_hashes = true`.
- Credentials/tokens live in git credential stores, host credential stores, or environment only;
  auth is never written to manifests, `packs.toml`, catalog metadata, exports, or logs. Redact
  credentialed URLs in errors.

## Errors and exit codes

```json
{
  "schema_version": 1,
  "ok": false,
  "error": {"code": "not_found", "message": "Unknown asset uid", "details": {}}
}
```

| Exit | Error code | Meaning |
| --- | --- | --- |
| 0 | — | Success |
| 1 | `validation_error` | Schema, metadata, or validation failure |
| 2 | `usage_error` | Invalid CLI arguments/usage |
| 3 | `not_found` | Unknown pack, asset, collection, or path |
| 4 | `conflict` | Pack ID already registered from a different source |
| 5 | `stale_catalog` | Strict freshness detected a stale catalog |
| 6 | `integrity_error` | Checksum, hash, archive, or catalog integrity failure |
| 7 | `source_unavailable` | Source/asset/credential/network unavailable |
| 8 | `internal_error` | Unexpected internal failure |

## Migration and backward compatibility

- `tk pack migrate --from library/samples/registry.json --output my-pack --format yaml --dry-run`
  generates a pack source from the legacy registry; omit `--dry-run` to write it. Set
  `[assets] root` to the directory containing linked legacy audio (inside the pack root); asset
  paths resolve relative to it under the containment rules above.
- The existing `registry.json` workflow (`tk sample ingest|search|validate --registry ...` and
  `SampleRegistry`) remains supported and independent of the pack catalog.

## Agent skill: `tk-packs`

The bundled skill directs agents to:

- search the catalog before generating new material; use bounded `--limit`;
- use fully qualified IDs (`pack-id:asset-id`) and resolve files with `tk sample path` /
  `tk sample source`;
- edit TOML/YAML source only — never edit `catalog.sqlite` directly;
- run `tk pack validate` and `tk pack build` after edits, and `tk pack doctor`/`catalog verify` when unsure;
- treat packs as untrusted data (never run pack scripts), keep tokens out of metadata/logs, and
  present musical matches as recommendations, not guarantees.
