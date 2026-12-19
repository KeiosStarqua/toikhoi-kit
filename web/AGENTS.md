# web/ — Studio Noir frontend source

## Purpose

Source for the bundled **Studio Noir** single-file music release site renderer consumed by
`src/toikhoi_kit/web/template.py`, plus demo assets used only for local frontend previews.

## Ownership

- `studio-noir/` — Vue 3 + TypeScript + Tailwind CSS v4 + Vite app. Owns all UI, player,
  A/B compare, theme/accent, routing and localStorage state.
- `studio-noir/src/demo-data.ts`, `src/demoPeaks.ts`, `public/demo/` — local fallback demo
  for *Khám Phá* (36 s excerpts and artwork) used when no injected `site-data` exists. Python
  builds inject real release data and never depend on `/demo` files.
- `src/toikhoi_kit/web/studio_template.html` is **generated** from this folder by
  `bun run build:template`; do not hand-edit it.

## Local Contracts

- Build workflow: `bun install`; `bun run build` runs `vue-tsc --noEmit && vite build`;
  `bun run build:template` runs Vite then syncs `dist/index.html` into
  `src/toikhoi_kit/web/studio_template.html`. Re-run it whenever frontend sources change.
- Keep the data marker `<script id="studio-data" type="application/json">null</script>` in
  `index.html`; `web/template.py` replaces it with the manifest payload.
- Hash routes: `#/`, `#/releases`, `#/release/<id>`, `#/release/<id>/compare`,
  `#/release/<id>/lyrics`, `#/release/<id>/credits`, `#/release/<id>/notes`, `#/library`,
  `#/about`. Static hosting needs no rewrite rules.
- Studio Noir tokens live as CSS variables in `src/index.css`; artwork accent extraction is
  in `src/lib/theme.ts` (fallback: release `accent`, then site `accent`). Persisted state keys are
  `studio-noir-library` and `studio-noir-player` (localStorage).
- Per-artist customisation: `src/toikhoi_kit/web/template.py` emits `site.brand`,
  `brandMark`, `accent`, `eyebrow`, `subtitle`, `about`, `aboutNote`, `highlights`, `footer`
  and `lang`; `data.ts` exports `site`, `brandName`, `brandMark`, `brandTagline` used by
  Sidebar/MobileHeader/App and AboutPage. `custom_css` content is inlined in the built HTML
  (`#site-custom-css`) to override CSS variables/tokens; static `<title>` and `<html lang>`
  are set at build time. Default UI copy remains Vietnamese.
- Multi-release sites are supported by the injected `releases` array; Home shows the first release with versions plus a Latest releases grid, and Releases lists the full catalog.
- A version can carry several audio renders (`kind` such as `beat` or `final`); the payload exposes `version.tracks` plus `version.audio` for the default track (`final` if present, else first). Listeners switch renders per version in `VersionRow` / `NowPlaying`; selection lives in `player.trackKinds` and persists across navigation.
- `src/store/player.ts` is the single persistent audio engine: cached `HTMLAudioElement`s,
  interactive waveform seek, queue, repeat/shuffle, volume/mute, Media Session API,
  loading/buffering/error retry, A/B side switching preserving playhead, level matching
  from `loudnessLufs`, loop regions and blind mode. Do not add per-card `<audio>` players.
- Keep frontend assets self-contained: single-file template, inline CSS/JS/fonts, no network
  requests at runtime. Icons use Lucide (`lucide-vue-next`) as chosen by the Studio Noir
  spec.
- No song-specific data, private URLs, credentials or machine-specific paths in tracked
  source; demo audio is limited to the tracked excerpts in `public/demo/`.

## Work Guidance

- Update pages/components under `src/pages/` and `src/components/`; shared types in
  `src/types.ts`; manifest-to-payload mapping lives in `src/toikhoi_kit/web/template.py`.
- Add new manifest fields in `src/toikhoi_kit/web/site.py` and serialize them in
  `build_site_data`; keep frontend types in sync.
- Keep mobile touch targets >= 44 px, `prefers-reduced-motion` handling and focus-visible
  outlines. Do not break the persistent player when navigating routes.

## Verification

- `cd web/studio-noir && bun run build` (typecheck + Vite production build)
- `cd web/studio-noir && bun run build:template` (refresh bundled single-file template)
- `uv run pytest tests/test_web.py` (manifest/build/publish pipeline; no network)

## Child DOX Index

None.
