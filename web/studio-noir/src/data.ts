import { demoData } from "./demo-data";
import type { Playable, StudioData, StudioRelease, StudioVersion } from "./types";

function parseInjected(): StudioData | null {
  try {
    const node = document.getElementById("studio-data");
    if (!node?.textContent) return null;
    const parsed = JSON.parse(node.textContent) as Partial<StudioData> | null;
    if (!parsed || !Array.isArray(parsed.releases) || parsed.releases.length === 0) return null;
    return parsed as StudioData;
  } catch {
    return null;
  }
}

export const studioData: StudioData = parseInjected() ?? demoData;

export const releases: StudioRelease[] = studioData.releases;
export const site = studioData.site;
export const brandName = site.brand?.trim() || releases[0]?.artist || "Studio Noir";
export const brandMark = site.brandMark?.trim() || brandName.slice(0, 1).toUpperCase() || "S";
export const brandTagline = site.eyebrow?.trim() || "Studio Noir";

export const catalog = new Map<string, Playable>();

export function versionKey(releaseId: string, versionId: string): string {
  return `${releaseId}::${versionId}`;
}

for (const release of releases) {
  for (const version of release.versions) {
    const key = versionKey(release.id, version.id);
    catalog.set(key, {
      key,
      releaseId: release.id,
      versionId: version.id,
      release,
      version,
    });
  }
}

export function getPlayable(key: string | null | undefined): Playable | undefined {
  if (!key) return undefined;
  return catalog.get(key);
}

export function getRelease(releaseId: string | null | undefined): StudioRelease | undefined {
  if (!releaseId) return undefined;
  return releases.find((release) => release.id === releaseId);
}

export function getReleaseVersions(releaseId: string): Playable[] {
  const release = getRelease(releaseId);
  if (!release) return [];
  return release.versions.map((version) => getPlayable(versionKey(release.id, version.id))!).filter(Boolean);
}

export function getFeaturedVersion(release: StudioRelease): StudioVersion | undefined {
  return release.versions.find((version) => version.featured) ?? release.versions[0];
}

export function firstPlayableKey(release: StudioRelease): string | null {
  const version = release.versions.find((item) => Boolean(item.audio));
  return version ? versionKey(release.id, version.id) : null;
}

export function defaultComparePair(release: StudioRelease): [string, string] {
  const playable = release.versions.filter((version) => Boolean(version.audio));
  if (!playable.length) return ["", ""];
  const b = playable.find((version) => version.featured) ?? playable[playable.length - 1];
  const a =
    playable.filter((version) => version.id !== b.id && !version.featured).slice(-1)[0] ?? playable[0];
  return [versionKey(release.id, a.id), versionKey(release.id, b.id)];
}

export function allPlayableVersions(): Playable[] {
  return [...catalog.values()];
}
