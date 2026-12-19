<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  BookOpen,
  ChevronDown,
  GitCompareArrows,
  Heart,
  ListMusic,
  Maximize2,
  Mic,
  Pause,
  Play,
  Repeat,
  Repeat1,
  Shuffle,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
} from "lucide-vue-next";
import { versionTracks } from "../data";
import { formatTime } from "../lib/format";
import { activePlayable, player, selectedTrackFor } from "../store/player";
import { library } from "../store/library";
import Cover from "./Cover.vue";
import LyricsPanel from "./LyricsPanel.vue";
import Waveform from "./Waveform.vue";

const dragY = ref(0);
const startY = ref<number | null>(null);
let touchDragging = false;

const release = computed(() => activePlayable.value?.release);
const version = computed(() => activePlayable.value?.version);
const key = computed(() => activePlayable.value?.key ?? "");
const progress = computed(() => (player.duration > 0 ? Math.min(1, player.currentTime / player.duration) : 0));
const tracks = computed(() => (version.value ? versionTracks(version.value) : []));
const selectedTrack = computed(() => (version.value ? selectedTrackFor(key.value, version.value) : undefined));
const isFavorite = computed(() => Boolean(release.value && library.favorites.includes(release.value.id)));

function onVolumeInput(event: Event) {
  player.setVolume(Number((event.target as HTMLInputElement).value));
}

function seekRatio(ratio: number) {
  if (player.duration > 0) player.seek(ratio * player.duration);
}

function onTouchStart(event: TouchEvent) {
  if (window.innerWidth >= 768) return;
  startY.value = event.touches[0]?.clientY ?? null;
  touchDragging = true;
}

function onTouchMove(event: TouchEvent) {
  if (!touchDragging || startY.value == null) return;
  const currentY = event.touches[0]?.clientY;
  if (currentY == null) return;
  const delta = currentY - startY.value;
  if (delta > 0) dragY.value = Math.min(delta * 0.85, 320);
}

function onTouchEnd() {
  if (!touchDragging) return;
  touchDragging = false;
  startY.value = null;
  if (dragY.value > 88) player.closeNowPlaying();
  dragY.value = 0;
}

function close() {
  player.closeNowPlaying();
}

watch(
  () => player.nowPlayingOpen,
  (open) => {
    document.body.style.overflow = open ? "hidden" : "";
    if (!open) dragY.value = 0;
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  document.body.style.overflow = "";
});
</script>

<template>
  <div
    v-if="player.nowPlayingOpen && activePlayable && release && version"
    class="fixed inset-0 z-50 overflow-hidden bg-canvas animate-overlay-in"
    :style="{
      transform: dragY > 0 ? `translateY(${dragY}px)` : undefined,
      transition: touchDragging ? 'none' : 'transform 220ms cubic-bezier(0.22, 1, 0.36, 1)',
    }"
    role="dialog"
    aria-modal="true"
    :aria-label="`Now Playing — ${release.title}`"
  >
    <div class="pointer-events-none absolute inset-0 overflow-hidden">
      <img
        v-if="release.artwork"
        :src="release.artwork"
        alt=""
        class="h-full w-full scale-150 object-cover opacity-30 blur-[110px] saturate-125"
      />
      <div
        class="absolute inset-0"
        :style="{
          background: `radial-gradient(80% 68% at 82% 8%, color-mix(in srgb, var(--accent) 20%, transparent), transparent 64%), radial-gradient(70% 60% at 10% 90%, color-mix(in srgb, var(--active) 13%, transparent), transparent 68%), color-mix(in srgb, var(--canvas) 74%, transparent)`,
        }"
      />
    </div>

    <div class="relative z-10 flex h-full flex-col">
      <header
        class="relative flex shrink-0 touch-none items-center justify-between px-4 pb-2 pt-3 md:px-8 md:pt-6"
        @touchstart="onTouchStart"
        @touchmove="onTouchMove"
        @touchend="onTouchEnd"
        @touchcancel="onTouchEnd"
      >
        <button
          type="button"
          class="grid h-11 w-11 place-items-center rounded-full border border-line/70 bg-surface/60 text-text backdrop-blur-md transition-transform active:scale-95"
          aria-label="Thu nhỏ Now Playing"
          @click="close"
        >
          <ChevronDown :size="20" />
        </button>
        <div class="absolute left-1/2 top-2 flex -translate-x-1/2 flex-col items-center gap-1.5 md:hidden">
          <span class="h-1 w-10 rounded-full bg-text/25" />
        </div>
        <span class="font-mono text-[10px] uppercase tracking-[0.22em] text-muted">Now Playing</span>
        <div class="flex items-center gap-2">
          <button
            type="button"
            class="grid h-11 w-11 place-items-center rounded-full text-muted transition-colors hover:text-text"
            :class="player.queueOpen ? 'text-accent' : ''"
            aria-label="Hàng đợi"
            @click="player.setQueueOpen(!player.queueOpen)"
          >
            <ListMusic :size="19" />
          </button>
        </div>
      </header>

      <div class="min-h-0 flex-1 overflow-y-auto px-5 pb-10 no-scrollbar md:px-8 md:overflow-hidden md:pb-8">
        <div class="mx-auto grid w-full max-w-[1220px] grid-cols-1 items-center gap-8 md:h-full md:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] md:gap-12">
          <!-- Artwork -->
          <div class="flex flex-col items-center justify-center gap-4 pt-2 md:pt-0">
            <div class="relative w-full max-w-[292px] sm:max-w-[340px] md:max-w-[460px]">
              <div class="absolute -inset-5 rounded-[16px] opacity-60 blur-2xl" :style="{ background: 'color-mix(in srgb, var(--accent) 20%, transparent)' }" />
              <div class="relative aspect-square w-full overflow-hidden rounded-[8px] cover-shadow">
                <Cover :release="release" />
              </div>
            </div>
            <div class="hidden items-center gap-3 font-mono text-[10px] uppercase tracking-[0.14em] text-faint md:flex">
              <span>{{ release.type }}</span>
              <span class="h-1 w-1 rounded-full bg-faint" />
              <span>{{ release.year }}</span>
              <span class="h-1 w-1 rounded-full bg-faint" />
              <span>{{ release.bpm }} BPM</span>
              <span class="h-1 w-1 rounded-full bg-faint" />
              <span>{{ release.key }}</span>
            </div>
          </div>

          <!-- Details -->
          <div class="flex min-h-0 flex-col gap-5 md:max-h-full md:justify-center md:overflow-y-auto md:pr-2 no-scrollbar">
            <div class="text-center md:text-left">
              <div class="flex items-center justify-center gap-2.5 font-mono text-[10px] uppercase tracking-[0.17em] text-muted md:justify-start">
                <span>{{ release.artist }}</span>
                <span class="h-1 w-1 rounded-full bg-faint" />
                <span>{{ version.id }} · {{ version.badge ?? version.title }}</span>
              </div>
              <h1 class="mt-2 font-display text-[38px] font-bold leading-[0.98] tracking-[-0.055em] md:text-[58px]">
                {{ release.title }}
              </h1>
              <div class="mt-2 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-[15px] text-muted md:justify-start">
                <span class="font-medium text-text/85">{{ version.title }}</span>
                <span v-if="version.subtitle" class="text-[13px]">· {{ version.subtitle }}</span>
                <button
                  type="button"
                  class="grid h-8 w-8 place-items-center rounded-full text-muted transition-colors hover:text-accent"
                  :aria-label="isFavorite ? 'Bỏ yêu thích' : 'Thêm vào yêu thích'"
                  @click="library.toggleFavorite(release.id)"
                >
                  <Heart :size="16" :class="isFavorite ? 'fill-accent text-accent' : ''" />
                </button>
              </div>
              <div v-if="tracks.length > 1" class="mt-3 flex flex-wrap items-center justify-center gap-2 md:justify-start" role="group" aria-label="Chọn bản phát">
                <span class="font-mono text-[10px] uppercase tracking-[0.16em] text-faint">Bản nghe</span>
                <button
                  v-for="track in tracks"
                  :key="track.kind"
                  type="button"
                  class="inline-flex h-11 items-center rounded-full border px-4 font-mono text-[10px] uppercase tracking-[0.1em] transition-colors"
                  :class="selectedTrack?.kind === track.kind ? 'border-accent bg-accent text-on-accent' : 'border-line text-muted hover:border-line-strong hover:text-text'"
                  :aria-pressed="selectedTrack?.kind === track.kind"
                  :aria-label="`Chọn bản ${track.label}`"
                  @click="player.setTrackKind(key, track.kind)"
                >
                  {{ track.label }}
                </button>
              </div>
              <p v-if="version.description" class="mx-auto mt-3 max-w-xl text-[13px] leading-relaxed text-muted/85 md:mx-0">
                {{ version.description }}
              </p>
            </div>

            <div class="rounded-2xl border border-line/60 bg-surface/45 p-4 backdrop-blur-md">
              <Waveform
                :peaks="version.peaks"
                :seed="key"
                :progress="progress"
                :height="64"
                :label="`Tiến trình ${version.title}`"
                @seek="seekRatio"
              />
              <div class="mt-2 flex items-center justify-between font-mono text-[11px] tabular text-faint">
                <span>{{ formatTime(player.currentTime) }}</span>
                <span v-if="player.loading" class="text-accent">Đang tải…</span>
                <span v-else-if="player.buffering" class="text-accent">Buffering…</span>
                <span v-else-if="player.error" class="text-danger">{{ player.error }}</span>
                <span v-else>{{ version.loudnessLufs != null ? `${version.loudnessLufs.toFixed(1)} LUFS` : release.duration }}</span>
                <span>{{ formatTime(player.duration || 0) }}</span>
              </div>
            </div>

            <div class="flex items-center justify-center gap-5 md:justify-between">
              <div class="flex items-center gap-3">
                <button
                  type="button"
                  class="grid h-11 w-11 place-items-center rounded-full transition-colors hover:text-text"
                  :class="player.shuffle ? 'text-accent' : 'text-muted'"
                  :aria-label="player.shuffle ? 'Tắt shuffle' : 'Bật shuffle'"
                  @click="player.toggleShuffle()"
                >
                  <Shuffle :size="18" />
                </button>
                <button type="button" class="grid h-12 w-12 place-items-center rounded-full text-muted transition-colors hover:text-text disabled:opacity-30" :disabled="!player.queue.length" aria-label="Bài trước" @click="player.prev()">
                  <SkipBack :size="22" fill="currentColor" />
                </button>
                <button
                  type="button"
                  class="grid h-16 w-16 place-items-center rounded-full bg-accent text-on-accent shadow-lg transition-transform duration-150 hover:brightness-105 active:scale-95"
                  :aria-label="player.playing ? 'Tạm dừng' : 'Phát'"
                  @click="player.togglePlay()"
                >
                  <Pause v-if="player.playing" :size="25" fill="currentColor" />
                  <Play v-else :size="25" fill="currentColor" class="ml-1" />
                </button>
                <button type="button" class="grid h-12 w-12 place-items-center rounded-full text-muted transition-colors hover:text-text disabled:opacity-30" :disabled="!player.queue.length" aria-label="Bài tiếp theo" @click="player.next()">
                  <SkipForward :size="22" fill="currentColor" />
                </button>
                <button
                  type="button"
                  class="grid h-11 w-11 place-items-center rounded-full transition-colors hover:text-text"
                  :class="player.repeat !== 'off' ? 'text-accent' : 'text-muted'"
                  :aria-label="`Repeat: ${player.repeat}`"
                  @click="player.cycleRepeat()"
                >
                  <Repeat1 v-if="player.repeat === 'one'" :size="18" />
                  <Repeat v-else :size="18" />
                </button>
              </div>
              <div class="hidden items-center gap-2 lg:flex">
                <button type="button" class="grid h-10 w-10 place-items-center rounded-full text-muted hover:text-text" :aria-label="player.muted ? 'Bật tiếng' : 'Tắt tiếng'" @click="player.toggleMute()">
                  <VolumeX v-if="player.muted || player.volume === 0" :size="17" />
                  <Volume2 v-else :size="17" />
                </button>
                <input
                  class="vol w-24"
                  type="range"
                  min="0"
                  max="1"
                  step="0.01"
                  :value="player.muted ? 0 : player.volume"
                  aria-label="Âm lượng"
                  @input="onVolumeInput"
                />
              </div>
            </div>

            <div class="border-t border-line/60 pt-4">
              <div class="mb-2 flex items-center justify-between">
                <h2 class="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.18em] text-muted">
                  <Mic :size="13" class="text-accent" />
                  Lời bài hát
                </h2>
                <div class="flex items-center gap-3 text-[11px]">
                  <a :href="`#/release/${release.id}/lyrics`" class="text-muted transition-colors hover:text-text" @click="player.closeNowPlaying()">Mở trang lời</a>
                  <a :href="`#/release/${release.id}/compare`" class="hidden items-center gap-1 text-muted transition-colors hover:text-text sm:flex" @click="player.closeNowPlaying()">
                    <GitCompareArrows :size="12" />
                    So sánh
                  </a>
                </div>
              </div>
              <LyricsPanel :release="release" compact />
            </div>

            <div class="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 border-t border-line/60 pt-4 text-[11.5px] text-muted md:justify-start">
              <a :href="`#/release/${release.id}`" class="inline-flex items-center gap-1.5 hover:text-text" @click="player.closeNowPlaying()">
                <Maximize2 :size="13" />
                Release detail
              </a>
              <a :href="`#/release/${release.id}/credits`" class="inline-flex items-center gap-1.5 hover:text-text" @click="player.closeNowPlaying()">
                <Heart :size="13" />
                Credits
              </a>
              <a :href="`#/release/${release.id}/notes`" class="inline-flex items-center gap-1.5 hover:text-text" @click="player.closeNowPlaying()">
                <BookOpen :size="13" />
                Production notes
              </a>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
