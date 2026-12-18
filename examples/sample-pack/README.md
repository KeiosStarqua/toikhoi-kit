# Example sample pack

Synthetic metadata-only pack demonstrating TK Pack System v1.0. It ships no audio:
asset `path` values resolve under `assets.root = "assets"` (for example
`assets/drums/soft-bedroom-kick-01.wav`). Replace them with real audio at those paths
before fetching, analyzing, or verifying hashes.

## Layout

- `pack.toml` — manifest: `pack` metadata, collection include/exclude globs, `assets.root`,
  and `build` settings.
- `collections/drums/kicks.yaml` — one-shot assets (`collection.id: drums.kicks`) using
  defaults and recursive object merge.
- `collections/melodic/loops.yaml` — loop assets (`collection.id: melodic.loops`) with
  `music`, `audio`, `loop`, `quality`, `provenance`, `rights`, and namespaced `extensions`.

`assets/*.wav` files are intentionally absent. Manifest and collection references are
relative to the pack root; resolved asset paths must stay inside it.

## Usage

```sh
tk pack validate examples/sample-pack
tk pack add examples/sample-pack
tk pack build
tk pack status
tk catalog verify
tk sample search --pack-id example/sample-pack --json
tk sample info example/sample-pack:soft-bedroom-kick-01
tk sample source example/sample-pack:soft-bedroom-kick-01
tk sample fetch example/sample-pack:ambient-guitar-loop-cmaj7-01 --out ./fetched
```

`tk pack validate` checks schema keys, globs, collection IDs, defaults rules, unique asset IDs,
and path containment. Missing audio files are reported by `tk pack path`/`tk sample verify` and
`tk pack doctor`; metadata still builds and searches.
