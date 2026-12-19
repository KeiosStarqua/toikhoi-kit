import { computed, reactive, watch } from "vue";
import {
  allPlayableVersions,
  defaultComparePair,
  defaultTrack,
  getPlayable,
  getReleaseVersions,
  releases,
  versionTracks,
} from "../data";
import type { Playable, StudioTrack, StudioVersion } from "../types";
import { library } from "./library";

type RepeatMode = "off" | "all" | "one";
export type CompareSide = "A" | "B";

export interface CompareState {
  enabled: boolean;
  aKey: string | null;
  bKey: string | null;
  activeSide: CompareSide;
  levelMatch: boolean;
  blind: boolean;
  loopRegionId: string | null;
  loopOn: boolean;
}

export interface PlayOptions {
  queue?: string[];
  preserveTime?: boolean;
  time?: number;
  startTime?: number;
  autoplay?: boolean;
  keepCompare?: boolean;
}

interface PlayerState {
  currentKey: string | null;
  playing: boolean;
  loading: boolean;
  buffering: boolean;
  currentTime: number;
  duration: number;
  volume: number;
  muted: boolean;
  error: string | null;
  queue: string[];
  queueIndex: number;
  repeat: RepeatMode;
  shuffle: boolean;
  compare: CompareState;
  trackKinds: Record<string, string>;
  nowPlayingOpen: boolean;
  queueOpen: boolean;
  playKey: (key: string, options?: PlayOptions) => void;
  prepareKey: (key: string) => void;
  togglePlay: () => void;
  next: () => void;
  prev: () => void;
  seek: (seconds: number) => void;
  setVolume: (volume: number) => void;
  toggleMute: () => void;
  cycleRepeat: () => void;
  toggleShuffle: () => void;
  retry: () => void;
  openNowPlaying: () => void;
  closeNowPlaying: () => void;
  toggleNowPlaying: () => void;
  setQueueOpen: (open: boolean) => void;
  removeFromQueue: (key: string) => void;
  startCompare: (aKey: string, bKey: string) => void;
  setCompareSide: (side: CompareSide) => void;
  setCompareLevelMatch: (value: boolean) => void;
  setCompareBlind: (value: boolean) => void;
  setCompareLoopRegion: (id: string | null) => void;
  setCompareLoopOn: (value: boolean) => void;
  stopCompare: () => void;
  setTrackKind: (key: string, kind: string) => void;
}

const PREFS_KEY = "studio-noir-player";

function loadPrefs(): { volume: number; muted: boolean; repeat: RepeatMode; shuffle: boolean } {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) throw new Error("empty");
    const parsed = JSON.parse(raw) as Partial<Pick<PlayerState, "volume" | "muted" | "repeat" | "shuffle">>;
    return {
      volume: typeof parsed.volume === "number" ? clampVolume(parsed.volume) : 0.82,
      muted: Boolean(parsed.muted),
      repeat: parsed.repeat === "all" || parsed.repeat === "one" ? parsed.repeat : "off",
      shuffle: Boolean(parsed.shuffle),
    };
  } catch {
    return { volume: 0.82, muted: false, repeat: "off", shuffle: false };
  }
}

function clampVolume(value: number): number {
  return Math.min(1, Math.max(0, value));
}

function versionDisplay(version: StudioVersion, track?: StudioTrack): string {
  const base = `${version.id} — ${version.title}`;
  return track && versionTracks(version).length > 1 ? `${base} · ${track.label}` : base;
}

const EMPTY_COMPARE: CompareState = {
  enabled: false,
  aKey: null,
  bKey: null,
  activeSide: "A",
  levelMatch: true,
  blind: false,
  loopRegionId: null,
  loopOn: false,
};

function createPlayer(): PlayerState {
  const savedPrefs = loadPrefs();
  const audioCache = new Map<string, HTMLAudioElement>();
  const pendingTime = new Map<string, number>();
  let activeAudioKey: string | null = null;
  let mediaBound = false;

  const state = reactive<PlayerState>({
    currentKey: null,
    playing: false,
    loading: false,
    buffering: false,
    currentTime: 0,
    duration: 0,
    volume: savedPrefs.volume,
    muted: savedPrefs.muted,
    error: null,
    queue: [],
    queueIndex: 0,
    repeat: savedPrefs.repeat,
    shuffle: savedPrefs.shuffle,
    compare: { ...EMPTY_COMPARE },
    trackKinds: {},
    nowPlayingOpen: false,
    queueOpen: false,
    playKey: () => undefined,
    prepareKey: () => undefined,
    togglePlay: () => undefined,
    next: () => undefined,
    prev: () => undefined,
    seek: () => undefined,
    setVolume: () => undefined,
    toggleMute: () => undefined,
    cycleRepeat: () => undefined,
    toggleShuffle: () => undefined,
    retry: () => undefined,
    openNowPlaying: () => undefined,
    closeNowPlaying: () => undefined,
    toggleNowPlaying: () => undefined,
    setQueueOpen: () => undefined,
    removeFromQueue: () => undefined,
    startCompare: () => undefined,
    setCompareSide: () => undefined,
    setCompareLevelMatch: () => undefined,
    setCompareBlind: () => undefined,
    setCompareLoopRegion: () => undefined,
    setCompareLoopOn: () => undefined,
    stopCompare: () => undefined,
    setTrackKind: () => undefined,
  });

  const mediaSessionAvailable = (): boolean =>
    typeof navigator !== "undefined" && "mediaSession" in navigator;

  const bindMediaActions = () => {
    if (!mediaSessionAvailable() || mediaBound) return;
    mediaBound = true;
    const session = navigator.mediaSession;
    const safeSet = (action: MediaSessionAction, handler: MediaSessionActionHandler | null) => {
      try {
        session.setActionHandler(action, handler);
      } catch {
        // Unsupported actions are ignored per browser.
      }
    };
    safeSet("play", () => state.togglePlay());
    safeSet("pause", () => {
      if (activeAudioKey) audioCache.get(activeAudioKey)?.pause();
    });
    safeSet("previoustrack", () => state.prev());
    safeSet("nexttrack", () => state.next());
    safeSet("seekto", (details) => {
      if (details.seekTime != null) state.seek(details.seekTime);
    });
    safeSet("seekbackward", (details) => state.seek(state.currentTime - (details.seekOffset ?? 10)));
    safeSet("seekforward", (details) => state.seek(state.currentTime + (details.seekOffset ?? 10)));
  };

  const syncMediaMetadata = (playable: Playable, track?: StudioTrack) => {
    if (!mediaSessionAvailable() || typeof MediaMetadata === "undefined") return;
    bindMediaActions();
    let artwork: MediaImage[] = [];
    if (playable.release.artwork) {
      try {
        const url = new URL(playable.release.artwork, window.location.href);
        if (["http:", "https:", "data:", "blob:"].includes(url.protocol)) {
          artwork = [{ src: url.href, sizes: "512x512" }];
        }
      } catch {
        artwork = [];
      }
    }
    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: versionDisplay(playable.version, track),
        artist: playable.release.artist,
        album: playable.release.title,
        artwork,
      });
    } catch {
      // Metadata is an enhancement only.
    }
  };

  const updatePositionState = (el: HTMLAudioElement) => {
    if (!mediaSessionAvailable()) return;
    const duration = el.duration;
    if (!Number.isFinite(duration) || duration <= 0) return;
    try {
      navigator.mediaSession.setPositionState({
        duration,
        playbackRate: el.playbackRate,
        position: Math.min(Math.max(0, el.currentTime), duration),
      });
    } catch {
      // Ignore invalid transient position states.
    }
    try {
      navigator.mediaSession.playbackState = el.paused ? "paused" : "playing";
    } catch {
      // Ignore unsupported playbackState.
    }
  };

  const versionKeyOfAudioKey = (audioKey: string): string =>
    audioKey.slice(0, audioKey.lastIndexOf("::"));

  const matchedGain = (versionKey: string): number => {
    if (!state.compare.enabled || !state.compare.levelMatch) return 1;
    const a = getPlayable(state.compare.aKey);
    const b = getPlayable(state.compare.bKey);
    const current = getPlayable(versionKey);
    const values = [a?.version.loudnessLufs, b?.version.loudnessLufs].filter(
      (value): value is number => typeof value === "number" && Number.isFinite(value),
    );
    if (values.length !== 2 || typeof current?.version.loudnessLufs !== "number") return 1;
    const quietest = Math.min(...values);
    return Math.min(1, 10 ** (-(current.version.loudnessLufs - quietest) / 20));
  };

  const applyVolumes = () => {
    for (const [audioKey, el] of audioCache) {
      el.volume = clampVolume(state.volume) * matchedGain(versionKeyOfAudioKey(audioKey));
      el.muted = state.muted;
    }
  };

  const activeLoop = (audioKey: string): { startSec: number; endSec: number } | null => {
    if (!state.compare.enabled || !state.compare.loopOn || !state.compare.loopRegionId) return null;
    const versionKey = versionKeyOfAudioKey(audioKey);
    if (versionKey !== state.compare.aKey && versionKey !== state.compare.bKey) return null;
    const playable = getPlayable(versionKey);
    const region = playable?.release.regions.find((item) => item.id === state.compare.loopRegionId);
    if (!region || region.endSec <= region.startSec) return null;
    return region;
  };

  const selectedTrack = (key: string, version: StudioVersion): StudioTrack | undefined => {
    const tracks = versionTracks(version);
    const chosen = state.trackKinds[key];
    return tracks.find((track) => track.kind === chosen) ?? defaultTrack(version) ?? tracks[0];
  };

  const audioFor = (key: string, track: StudioTrack): HTMLAudioElement => {
    const audioKey = `${key}::${track.kind}`;
    const existing = audioCache.get(audioKey);
    if (existing) return existing;
    const audio = new Audio();
    audio.preload = "metadata";
    audio.src = track.audio;
    audio.volume = clampVolume(state.volume);
    audio.muted = state.muted;
    audioCache.set(audioKey, audio);

    audio.addEventListener("loadedmetadata", () => {
      if (pendingTime.has(audioKey)) {
        const target = pendingTime.get(audioKey)!;
        pendingTime.delete(audioKey);
        try {
          audio.currentTime = Math.min(target, Number.isFinite(audio.duration) ? audio.duration : target);
        } catch {
          // Ignore transient seek errors while metadata settles.
        }
      }
      if (activeAudioKey === audioKey) {
        state.duration = Number.isFinite(audio.duration) ? audio.duration : 0;
        state.loading = false;
        updatePositionState(audio);
      }
    });
    audio.addEventListener("timeupdate", () => {
      if (activeAudioKey !== audioKey) return;
      const loop = activeLoop(audioKey);
      if (loop && audio.currentTime >= loop.endSec) {
        try {
          audio.currentTime = loop.startSec;
        } catch {
          // Ignore seek failures.
        }
        state.currentTime = loop.startSec;
        updatePositionState(audio);
        return;
      }
      state.currentTime = audio.currentTime;
      updatePositionState(audio);
    });
    audio.addEventListener("play", () => {
      if (activeAudioKey === audioKey) {
        state.playing = true;
        state.error = null;
      }
      updatePositionState(audio);
    });
    audio.addEventListener("playing", () => {
      if (activeAudioKey === audioKey) {
        state.playing = true;
        state.buffering = false;
        state.loading = false;
      }
    });
    audio.addEventListener("canplay", () => {
      if (activeAudioKey === audioKey) {
        state.loading = false;
        state.buffering = false;
      }
    });
    audio.addEventListener("waiting", () => {
      if (activeAudioKey === audioKey) state.buffering = true;
    });
    audio.addEventListener("pause", () => {
      if (activeAudioKey === audioKey) state.playing = false;
      updatePositionState(audio);
    });
    audio.addEventListener("ended", () => {
      if (activeAudioKey !== audioKey) return;
      if (state.repeat === "one") {
        try {
          audio.currentTime = 0;
        } catch {
          // Ignore.
        }
        void audio.play().catch(() => {
          state.playing = false;
        });
        return;
      }
      state.playing = false;
      state.next();
    });
    audio.addEventListener("error", () => {
      if (activeAudioKey !== audioKey) return;
      state.playing = false;
      state.loading = false;
      state.buffering = false;
      state.error = "Không tải được file âm thanh này. Kiểm tra file rồi thử lại.";
    });
    return audio;
  };

  const queueFor = (playable: Playable): string[] => {
    const queue = getReleaseVersions(playable.releaseId)
      .filter((item) => Boolean(item.version.audio))
      .map((item) => item.key);
    return queue.includes(playable.key) ? queue : [playable.key];
  };

  const playKeyCore = (key: string, options: PlayOptions = {}) => {
    const playable = getPlayable(key);
    if (!playable) return;
    const track = selectedTrack(key, playable.version);
    if (!track?.audio) {
      state.error = playable.version.emptyNote ?? "Bản này chưa có file âm thanh.";
      return;
    }
    const audioKey = `${key}::${track.kind}`;
    const previous = activeAudioKey ? audioCache.get(activeAudioKey) : undefined;
    const previousTime = previous?.currentTime ?? state.currentTime;
    const previousPlaying = previous ? !previous.paused : state.playing;
    if (previous && activeAudioKey !== audioKey) previous.pause();

    const audio = audioFor(key, track);
    const targetTime = options.preserveTime ? (options.time ?? previousTime) : (options.startTime ?? state.currentTime ?? 0);
    const seekTime = options.startTime ?? (options.preserveTime ? targetTime : 0);
    if (seekTime > 0) {
      if (audio.readyState >= 1) {
        try {
          audio.currentTime = Math.min(seekTime, Number.isFinite(audio.duration) ? audio.duration : seekTime);
        } catch {
          pendingTime.set(audioKey, seekTime);
        }
      } else {
        pendingTime.set(audioKey, seekTime);
      }
    } else {
      pendingTime.delete(audioKey);
      try {
        audio.currentTime = 0;
      } catch {
        // Ignore.
      }
    }

    activeAudioKey = audioKey;
    const queue = options.queue ?? state.queue;
    const queueIndex = queue.indexOf(key);
    const inComparePair = key === state.compare.aKey || key === state.compare.bKey;
    const compareEnabled = options.keepCompare ?? (state.compare.enabled && inComparePair);
    const activeSide: CompareSide = compareEnabled && key === state.compare.bKey ? "B" : compareEnabled ? "A" : state.compare.activeSide;
    const autoplay = options.autoplay ?? true;
    Object.assign(state, {
      currentKey: key,
      currentTime: seekTime > 0 ? seekTime : 0,
      duration: Number.isFinite(audio.duration) ? audio.duration : 0,
      loading: audio.readyState < 2,
      buffering: false,
      error: null,
      playing: autoplay || (options.preserveTime && previousPlaying) || false,
      queue,
      queueIndex: queueIndex >= 0 ? queueIndex : state.queueIndex,
      compare: { ...state.compare, enabled: compareEnabled, activeSide },
    });
    applyVolumes();
    syncMediaMetadata(playable, track);
    if (autoplay) library.pushRecent(key);
    if (autoplay || (options.preserveTime && previousPlaying)) {
      void audio.play().catch((err: unknown) => {
        const errorName = err instanceof DOMException ? err.name : "";
        if (errorName === "AbortError") return;
        state.playing = false;
        state.loading = false;
        state.error = "Không phát được bản này. Kiểm tra file âm thanh rồi thử lại.";
      });
    } else {
      state.playing = false;
    }
  };

  const playReleaseFrom = (key: string, autoplay = true) => {
    const playable = getPlayable(key);
    if (!playable) return;
    playKeyCore(key, { queue: queueFor(playable), autoplay });
  };

  const ensureInitialKey = (): string | null => {
    if (state.currentKey) return state.currentKey;
    const release = releases[0];
    if (!release) return null;
    const featured = release.versions.find((version) => version.featured && version.audio) ?? release.versions.find((version) => version.audio);
    return featured ? `${release.id}::${featured.id}` : null;
  };

  if (mediaSessionAvailable()) bindMediaActions();

  Object.assign(state, {
    playKey: (key: string, options: PlayOptions = {}) => {
      const playable = getPlayable(key);
      if (!playable) return;
      playKeyCore(key, { ...options, queue: options.queue ?? queueFor(playable) });
    },
    prepareKey: (key: string) => {
      if (state.currentKey) return;
      const playable = getPlayable(key);
      if (!playable) return;
      playKeyCore(key, { queue: queueFor(playable), autoplay: false });
    },
    togglePlay: () => {
      const key = ensureInitialKey();
      if (!key) return;
      if (!state.currentKey) {
        playReleaseFrom(key, true);
        return;
      }
      const audio = activeAudioKey ? audioCache.get(activeAudioKey) : undefined;
      if (!audio) {
        playReleaseFrom(key, true);
        return;
      }
      if (state.error) {
        playKeyCore(key, {
          preserveTime: true,
          time: state.currentTime,
          queue: state.queue,
          autoplay: true,
        });
        return;
      }
      if (audio.paused) {
        void audio.play().catch(() => {
          state.playing = false;
          state.error = "Không phát được bản này. Chạm để thử lại.";
        });
      } else {
        audio.pause();
      }
    },
    next: () => {
      const queue = state.queue.length ? state.queue : state.currentKey ? [state.currentKey] : [];
      if (!queue.length) return;
      let index = Math.max(0, state.queueIndex);
      if (state.shuffle && queue.length > 1) {
        let nextIndex = index;
        while (nextIndex === index) nextIndex = Math.floor(Math.random() * queue.length);
        index = nextIndex;
      } else if (index + 1 < queue.length) {
        index += 1;
      } else if (state.repeat === "all") {
        index = 0;
      } else {
        if (activeAudioKey) audioCache.get(activeAudioKey)?.pause();
        state.playing = false;
        return;
      }
      playKeyCore(queue[index], { queue, autoplay: true });
    },
    prev: () => {
      if (state.currentTime > 3) {
        state.seek(0);
        return;
      }
      const queue = state.queue.length ? state.queue : state.currentKey ? [state.currentKey] : [];
      if (!queue.length) return;
      let index = Math.max(0, state.queueIndex);
      if (index > 0) index -= 1;
      else if (state.repeat === "all") index = queue.length - 1;
      else {
        state.seek(0);
        return;
      }
      playKeyCore(queue[index], { queue, autoplay: true });
    },
    seek: (seconds: number) => {
      if (!state.currentKey || !activeAudioKey) return;
      const audio = audioCache.get(activeAudioKey);
      if (!audio) return;
      const max = Number.isFinite(audio.duration) ? audio.duration : seconds;
      const target = Math.min(Math.max(0, seconds), max);
      if (audio.readyState >= 1) {
        try {
          audio.currentTime = target;
        } catch {
          pendingTime.set(activeAudioKey, target);
        }
      } else {
        pendingTime.set(activeAudioKey, target);
      }
      state.currentTime = target;
      updatePositionState(audio);
    },
    setVolume: (volume: number) => {
      state.volume = clampVolume(volume);
      applyVolumes();
    },
    toggleMute: () => {
      state.muted = !state.muted;
      applyVolumes();
    },
    cycleRepeat: () => {
      state.repeat = state.repeat === "off" ? "all" : state.repeat === "all" ? "one" : "off";
    },
    toggleShuffle: () => {
      state.shuffle = !state.shuffle;
    },
    retry: () => {
      if (!state.currentKey) return;
      playKeyCore(state.currentKey, {
        preserveTime: true,
        time: state.currentTime,
        queue: state.queue,
        autoplay: true,
      });
    },
    openNowPlaying: () => {
      state.nowPlayingOpen = true;
    },
    closeNowPlaying: () => {
      state.nowPlayingOpen = false;
    },
    toggleNowPlaying: () => {
      state.nowPlayingOpen = !state.nowPlayingOpen;
    },
    setQueueOpen: (open: boolean) => {
      state.queueOpen = open;
    },
    removeFromQueue: (key: string) => {
      if (state.queue.length <= 1) return;
      const index = state.queue.indexOf(key);
      if (index < 0) return;
      const queue = state.queue.filter((item) => item !== key);
      if (key === state.currentKey) {
        const nextKey = queue[Math.min(index, queue.length - 1)];
        playKeyCore(nextKey, { queue, autoplay: state.playing });
        return;
      }
      state.queue = queue;
      state.queueIndex = state.currentKey ? Math.max(0, queue.indexOf(state.currentKey)) : 0;
    },
    startCompare: (aKey: string, bKey: string) => {
      if (!aKey || !bKey) return;
      const same = state.compare.aKey === aKey && state.compare.bKey === bKey && state.compare.enabled;
      if (!same) {
        const currentInPair = state.currentKey === aKey || state.currentKey === bKey;
        const side: CompareSide = state.currentKey === bKey ? "B" : "A";
        const compare: CompareState = {
          ...state.compare,
          enabled: true,
          aKey,
          bKey,
          activeSide: side,
          loopRegionId: state.compare.loopRegionId ?? getPlayable(aKey)?.release.regions[0]?.id ?? null,
        };
        state.compare = compare;
        if (!currentInPair) {
          playKeyCore(side === "A" ? aKey : bKey, { queue: [aKey, bKey], autoplay: false, keepCompare: true });
        } else {
          state.queue = [aKey, bKey];
          state.queueIndex = side === "A" ? 0 : 1;
        }
      }
      applyVolumes();
    },
    setCompareSide: (side: CompareSide) => {
      const target = side === "A" ? state.compare.aKey : state.compare.bKey;
      if (!target) return;
      const oldAudio = activeAudioKey ? audioCache.get(activeAudioKey) : undefined;
      const time = oldAudio ? oldAudio.currentTime : state.currentTime;
      const wasPlaying = oldAudio ? !oldAudio.paused : state.playing;
      if (state.currentKey === target) {
        state.compare = { ...state.compare, enabled: true, activeSide: side };
        return;
      }
      state.compare = { ...state.compare, enabled: true, activeSide: side };
      playKeyCore(target, {
        queue: [state.compare.aKey, state.compare.bKey].filter((item): item is string => Boolean(item)),
        preserveTime: true,
        time,
        autoplay: wasPlaying,
        keepCompare: true,
      });
    },
    setCompareLevelMatch: (value: boolean) => {
      state.compare = { ...state.compare, levelMatch: value };
      applyVolumes();
    },
    setCompareBlind: (value: boolean) => {
      state.compare = { ...state.compare, blind: value };
    },
    setCompareLoopRegion: (id: string | null) => {
      state.compare = { ...state.compare, loopRegionId: id, loopOn: id ? state.compare.loopOn : false };
    },
    setCompareLoopOn: (value: boolean) => {
      state.compare = { ...state.compare, loopOn: value };
    },
    stopCompare: () => {
      state.compare = { ...state.compare, enabled: false, loopOn: false };
      applyVolumes();
    },
    setTrackKind: (key: string, kind: string) => {
      const playable = getPlayable(key);
      if (!playable) return;
      const tracks = versionTracks(playable.version);
      if (!tracks.some((track) => track.kind === kind)) return;
      if (selectedTrack(key, playable.version)?.kind === kind) return;
      if (state.currentKey === key) {
        const oldAudio = activeAudioKey ? audioCache.get(activeAudioKey) : undefined;
        const time = oldAudio?.currentTime ?? state.currentTime;
        const wasPlaying = oldAudio ? !oldAudio.paused : state.playing;
        oldAudio?.pause();
        state.trackKinds = { ...state.trackKinds, [key]: kind };
        playKeyCore(key, {
          preserveTime: true,
          time,
          queue: state.queue,
          autoplay: wasPlaying,
        });
      } else {
        state.trackKinds = { ...state.trackKinds, [key]: kind };
      }
    },
  });

  return state;
}

export const player = createPlayer();

watch(
  () => [player.volume, player.muted, player.repeat, player.shuffle],
  () => {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({
          volume: player.volume,
          muted: player.muted,
          repeat: player.repeat,
          shuffle: player.shuffle,
        }),
      );
    } catch {
      // Storage is optional.
    }
  },
);

export const activePlayable = computed(() => getPlayable(player.currentKey));

export function selectedTrackFor(key: string, version: StudioVersion): StudioTrack | undefined {
  const tracks = versionTracks(version);
  const chosen = player.trackKinds[key];
  return tracks.find((track) => track.kind === chosen) ?? defaultTrack(version) ?? tracks[0];
}

export const activeTrack = computed(() =>
  activePlayable.value
    ? selectedTrackFor(activePlayable.value.key, activePlayable.value.version)
    : undefined,
);

export function defaultPairForRelease(releaseId: string): [string, string] {
  const release = releases.find((item) => item.id === releaseId);
  if (!release) return ["", ""];
  return defaultComparePair(release);
}

export function firstPlayable(): Playable | undefined {
  return allPlayableVersions().find((item) => Boolean(item.version.audio));
}
