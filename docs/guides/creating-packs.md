# Creating packs

## 1. Scaffold and manifest

```sh
tk pack init my-pack
cd my-pack
```

Edit `pack.toml` (or `pack.yaml`/`pack.yml`):

```toml
schema_version = 1

[pack]
id = "my-org/my-pack"        # lowercase namespace/name, no colon
name = "My Pack"
version = "0.1.0"
description = "Optional summary"
authors = ["Your Name"]
license = "CC0-1.0"          # required
visibility = "private"       # public | private, default private
keywords = ["drums", "loops"]

[compatibility]
kit = ">=0.1"

[collections]
include = ["collections/**/*.yaml", "collections/**/*.yml"]
exclude = ["collections/**/_*.yaml"]

[assets]
root = "assets"              # optional; default "."

[build]
strict = true
verify_hashes = false
```

Manifest, `[pack]`, `[collections]`, `[assets]`, `[build]`, and collection metadata keys are
strict; unknown keys fail validation. Use `[extensions]` or asset `extensions` for namespaced data.

## 2. Add collections

Collection files are discovered by the manifest `include` globs under `collections/`:

```yaml
schema_version: 1
collection:
  id: drums.kicks
  name: Drum One-Shots
  description: Short drum hits.

defaults:
  kind: one-shot
  tags: [synthetic]
  quality: {status: unknown}
  rights: {license: CC0-1.0, redistribution: allowed}

assets:
  - id: soft-kick-01
    name: Soft Kick 01
    path: drums/soft-kick-01.wav   # relative to assets.root
    instrument: drums.kick
    tags: [kick, soft]
    music:
      bpm: 90
      bars: 1
      key: C
    audio:
      format: wav
      codec: pcm_s24le
      sample_rate: 48000
      channels: 1
      bit_depth: 24
      duration: 0.45
    quality:
      status: raw
      qc_passed: false
    provenance:
      type: synthetic
      provider: my-pack
      processing: [synthesis]
```

Rules:

- `assets` is the list key; each asset requires `id`, `name`, `path`, and `kind`
  (`one-shot`, `loop`, `phrase`, `stem`, `texture`, `fx`, `midi`, `pattern`,
  `impulse-response`, `preset`).
- `defaults` merge into every asset: explicit asset values override, arrays replace, objects
  merge recursively, explicit `null` clears an inherited nullable field. `defaults` must not
  define `id` or `path`.
- Optional groups: `music` (bpm, key, chord, bars, time_signature, root_note, midi_note,
  tuning_hz), `audio` (format, codec, sample_rate, channels, bit_depth, frames, duration,
  peak_dbfs, rms_dbfs, lufs, dc_offset, sha256), `loop` (enabled, start_frame, end_frame,
  crossfade_ms, seamless), `quality` (status, qc_passed, score, checks, analysis), `provenance`
  (type, provider, model, parent_assets, processing), `rights` (license, redistribution),
  `reuse_notes`, and `extensions`. Unknown legacy top-level keys are preserved.
- Asset IDs are unique within the pack and never contain `:`. Fully qualified UID is
  `pack-id:asset-id`.
- Paths are relative to `<pack root>/<assets.root>` and must resolve inside the pack root; no
  absolute paths, `..`, or escaping symlinks. `assets.root` must also stay inside the pack root.
- A metadata-only pack validates; missing audio files are warnings and assets are marked
  unavailable until the files exist.

## 3. Scan, index, validate, build

```sh
tk pack scan .          # read-only diff of files under assets.root vs declared assets
tk pack index .         # write discovered metadata/hashes into collection source files
tk pack validate .
tk pack add .           # register in packs.toml
tk pack build
tk pack status
```

`index` writes source TOML/YAML; `build` writes `catalog.sqlite`. Never edit `catalog.sqlite`.
`tk pack validate` checks schema keys, globs, collection IDs, duplicate asset IDs, defaults rules,
path containment, and hash syntax. `tk pack doctor` reports missing audio and stale files.

## 4. Migrate an existing registry

```sh
tk pack migrate --from library/samples/registry.json --output my-pack --format yaml --dry-run
tk pack migrate --from library/samples/registry.json --output my-pack --format yaml
```

`--dry-run` prints the plan without writing. To reference linked legacy audio, place it under the
new pack root and set `[assets] root` to that directory; asset paths resolve relative to it and
must remain inside the pack root.

## 5. Publish

- Publish the directory as a local folder, Git repository, or HTTPS archive. Packs are data;
  never expect `tk` to execute anything inside them.
- Keep tokens out of manifests, collections, and logs; use git credential helpers or host
  credential stores.
- Run `tk schema validate <path>` or `tk schema export <name> --format json` to check schemas.
- See `examples/sample-pack/` for a complete synthetic example.
