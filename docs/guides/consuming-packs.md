# Consuming packs

## Register and manage

```sh
tk pack add <path-or-git-or-https-source>
tk pack list
tk pack info <pack-id>
tk pack path <pack-id>
tk pack enable <pack-id>   # or: tk pack disable <pack-id>
tk pack build              # --all rebuilds every pack; --force ignores incremental state
tk pack sync [<pack-id>]   # refresh remote sources at pinned revision
tk pack status
```

Packs are registered in `packs.toml`:

```toml
schema_version = 1
freshness = "auto"        # auto | strict | manual

[[packs]]
id = "example/sample-pack"
source = "examples/sample-pack"
source_type = "local"     # local | git | http
revision = "main"         # optional git ref/commit
enabled = true
priority = 0
```

- Config: `$TOIKHOI_KIT_CONFIG_DIR` or `${XDG_CONFIG_HOME:-~/.config}/toikhoi-kit/packs.toml`.
- Share checkouts: `${XDG_DATA_HOME:-~/.local/share}/toikhoi-kit`.
- Cache: `$TOIKHOI_KIT_CACHE_DIR` or `${XDG_CACHE_HOME:-~/.cache}/toikhoi-kit` — contains the
  disposable `catalog.sqlite`.
- Freshness: `auto` rebuilds stale packs before reads, `strict` fails with exit code 5 when stale,
  `manual` requires `tk pack build`.
- Same pack ID from a different source is a conflict (exit 4); remove the old pack first.

## Search and inspect

```sh
tk sample search --instrument drums.kick --category drums --limit 10 --json
tk sample search --text "warm kick" --tag soft --kind one-shot --json
tk sample search --bpm 90 --bpm-tolerance 3 --key C --json
tk sample search --pack-id example/sample-pack --verified --qc-passed --available --json
tk sample list --pack-id example/sample-pack
tk sample info example/sample-pack:soft-bedroom-kick-01
tk sample source example/sample-pack:soft-bedroom-kick-01
tk sample path example/sample-pack:soft-bedroom-kick-01
tk sample recommend --bpm 90 --key C --limit 5 --json
```

SearchQuery filters: text, `pack_ids` (`--pack-id`), `collection_ids` (`--collection-id`), kind,
instrument, category, bpm + tolerance, key, chord, tags, verified, `qc_passed`, loopable,
available, `limit` (default 20), `offset` (default 0). Results include UID
`pack-id:asset-id`, source navigation (`source_file`, `source_pointer`, `source_line`),
availability, and `match_reasons`. BPM/harmony matches (tolerance, half/double-time,
time-stretch, enharmonic/relative/chord tones/transposition) are recommendations, not guarantees.
JSON output is the search response envelope documented in
`docs/specifications/tk-pack-v1.md`.

## Use audio files

```sh
tk sample fetch example/sample-pack:ambient-guitar-loop-cmaj7-01 --out ./fetched
tk sample verify <uid>            # or --all
tk sample play <uid>
tk sample analyze <uid>
tk sample qc <uid>                # or --all
tk sample export <uid>
```

- `tk sample path` prints the resolved local file path and fails if the file is unavailable;
  `tk sample source` shows where the asset is authored.
- `fetch` copies the file into `--out` and verifies SHA-256 when recorded. Missing QC is never
  treated as passed; `verified`/`qc_passed` filters require explicit true values.
- `analyze` and `qc` report findings without mutating curated source; edit collection files and
  rebuild to keep metadata changes.
- Packs are untrusted data: `tk` never executes pack content.

## Catalog and schemas

```sh
tk catalog info
tk catalog stats
tk catalog path
tk catalog verify
tk catalog rebuild
tk catalog clean
tk catalog doctor
tk pack doctor
tk schema list
tk schema show sample
tk schema export collection --format json
tk schema validate path/to/document.json
```

`catalog.sqlite` is disposable: `tk catalog rebuild` or `clean` then `build` regenerates it
atomically, keeping the last valid catalog if a compile fails. Schemas are JSON Schema draft
2020-12; `sample` is the asset schema.

## Output modes and errors

Human output is the default on a TTY; piped stdout defaults to JSON. `--json`/`--human` force a
mode, `--quiet` gives minimal values, `--verbose` writes diagnostics to stderr. Errors use a JSON
envelope with `error.code` and documented exit codes (1 validation, 2 usage, 3 not found,
4 conflict, 5 stale catalog, 6 integrity, 7 source unavailable, 8 internal).

## Legacy registry and migration

The existing `registry.json` commands (`tk sample ingest|search|validate --registry ...`) and
`SampleRegistry` remain supported unchanged. Convert an existing registry:

```sh
tk pack migrate --from library/samples/registry.json --output my-pack --format yaml --dry-run
```

Linked legacy audio can be referenced via `[assets] root`, which must resolve inside the pack root.

## Agent workflow (`tk-packs`)

Search before generating, bound `--limit`, use fully qualified IDs, resolve files via
`tk sample path`/`source`, edit TOML/YAML rather than SQLite, validate/build after edits, keep
tokens out of metadata/logs, and treat musical matches as recommendations.
