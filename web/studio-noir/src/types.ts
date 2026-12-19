export type Theme = "dark" | "light";

export interface StudioSite {
  title: string;
  eyebrow?: string;
  subtitle?: string;
  brand?: string;
  brandMark?: string;
  accent?: string;
  about?: string;
  aboutNote?: string;
  highlights?: string[];
  footer?: string;
  lang?: string;
}

export interface Credit {
  role: string;
  name: string;
}

export interface LyricWord {
  text: string;
  startMs?: number;
  endMs?: number | null;
}

export interface LyricLine {
  id?: number;
  text: string;
  startMs?: number;
  endMs?: number | null;
  words?: LyricWord[];
}

export interface ProductionNote {
  title: string;
  date?: string;
  body: string;
}

export interface SocialLink {
  label: string;
  url: string;
}

export interface CompareRegion {
  id: string;
  label: string;
  startSec: number;
  endSec: number;
}

export interface StudioTrack {
  kind: string;
  label: string;
  audio: string;
  note?: string;
  peaks?: number[];
}

export interface StudioVersion {
  id: string;
  number: string;
  title: string;
  subtitle?: string;
  description?: string;
  badge?: string;
  featured?: boolean;
  label?: string;
  note?: string;
  chips?: string[];
  audio?: string | null;
  tracks?: StudioTrack[];
  peaks?: number[];
  duration?: string;
  loudnessLufs?: number;
  released?: string;
  changelog?: string[];
  emptyNote?: string;
}

export interface StudioRelease {
  id: string;
  title: string;
  artist: string;
  type: string;
  year: string;
  releaseDate?: string;
  bpm?: number;
  key?: string;
  duration?: string;
  artwork?: string;
  accent?: string;
  description?: string;
  story?: string;
  credits: Credit[];
  lyrics: LyricLine[];
  notes: ProductionNote[];
  links: SocialLink[];
  regions: CompareRegion[];
  versions: StudioVersion[];
}

export interface StudioData {
  site: StudioSite;
  releases: StudioRelease[];
}

export interface Playable {
  key: string;
  releaseId: string;
  versionId: string;
  release: StudioRelease;
  version: StudioVersion;
}
