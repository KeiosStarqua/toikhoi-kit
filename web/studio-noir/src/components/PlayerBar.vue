<script setup lang="ts">
import { computed } from "vue";
import {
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
import { formatTime } from "../lib/format";
import { activePlayable, activeTrack, player } from "../store/player";
import { library } from "../store/library";
import Cover from "./Cover.vue";
import Waveform from "./Waveform.vue";

const release = computed(() => activePlayable.value?.release);
const version = computed(() => activePlayable.value?.version);
const key = computed(() => activePlayable.value?.key ?? "");
const versionLine = computed(() => {
  if (!version.value) return "";
  const base = `${version.value.id} — ${version.value.title}`;
  return (version.value.tracks?.length ?? 0) > 1 && activeTrack.value
    ? `${base} · ${activeTrack.value.label}`
    : base;
});
const progress = computed(() => {
  if (player.duration > 0) return Math.min(1, player.currentTime / player.duration);
  return 0;
});
const isFavorite = computed(() => Boolean(release.value && library.favorites.includes(release.value.id)));

function seekRatio(ratio: number) {
  if (player.duration > 0) player.seek(ratio * player.duration);
}

function onVolumeInput(event: Event) {
  player.setVolume(Number((event.target as HTMLInputElement).value));
}

function openLyrics() {
  if (!release.value) return;
  window.location.hash = `#/release/${release.value.id}/lyrics`;
  player.nowPlayingOpen = false;
}
</script>

<template>
  <template v-if="activePlayable && release && version">
    <!-- Desktop persistent player -->
    <footer class="fixed inset-x-0 bottom-0 z-40 hidden h-[92px] border-t border-line/70 glass-bar md:block">
      <div class="grid h-full grid-cols-[minmax(210px,0.8fr)_minmax(0,1.7fr)_minmax(210px,0.8fr)] items-center gap-5 px-5 lg:px-6">
        <div class="flex min-w-0 items-center gap-3">
          <button
            type="button"
            class="h-14 w-14 shrink-0 overflow-hidden rounded-[6px] cover-shadow"
            aria-label="Mở Now Playing"
            @click="player.openNowPlaying()"
          >
            <Cover :release="release" />
          </button>
          <div class="min-w-0">
            <button type="button" class="block max-w-full truncate text-left font-display text-[14px] font-semibold leading-tight tracking-[-0.01em] hover:text-accent" @click="player.openNowPlaying()">
              {{ release.title }}
            </button>
            <div class="mt-1 truncate text-[12px] text-muted">
              {{ versionLine }}
            </div>
            <div class="mt-0.5 truncate font-mono text-[10px] uppercase tracking-[0.1em] text-faint">
              {{ release.artist }}
            </div>
          </div>
          <button
            type="button"
            class="ml-1 grid h-9 w-9 shrink-0 place-items-center rounded-full text-muted transition-colors hover:text-text"
            :aria-label="isFavorite ? 'Bỏ yêu thích' : 'Thêm vào yêu thích'"
            @click="library.toggleFavorite(release.id)"
          >
            <Heart :size="16" :class="isFavorite ? 'fill-accent text-accent' : ''" />
          </button>
        </div>

        <div class="mx-auto flex w-full max-w-[760px] flex-col justify-center gap-1.5">
          <div class="flex items-center gap-2.5">
            <button type="button" class="grid h-9 w-9 place-items-center rounded-full text-muted transition-colors hover:text-text disabled:opacity-30" :disabled="!player.queue.length" aria-label="Bài trước" @click="player.prev()">
              <SkipBack :size="17" fill="currentColor" />
            </button>
            <button
              type="button"
              class="grid h-11 w-11 place-items-center rounded-full bg-accent text-on-accent transition-transform duration-150 hover:brightness-105 active:scale-95"
              :aria-label="player.playing ? 'Tạm dừng' : 'Phát'"
              @click="player.togglePlay()"
            >
              <Pause v-if="player.playing" :size="18" fill="currentColor" />
              <Play v-else :size="18" fill="currentColor" class="ml-0.5" />
            </button>
            <button type="button" class="grid h-9 w-9 place-items-center rounded-full text-muted transition-colors hover:text-text disabled:opacity-30" :disabled="!player.queue.length" aria-label="Bài tiếp theo" @click="player.next()">
              <SkipForward :size="17" fill="currentColor" />
            </button>
            <span class="w-9 shrink-0 text-right font-mono text-[10.5px] tabular text-faint">{{ formatTime(player.currentTime) }}</span>
            <Waveform
              class="min-w-0 flex-1"
              :peaks="version.peaks"
              :seed="key"
              :progress="progress"
              :height="32"
              :label="`Tiến trình ${version.title}`"
              @seek="seekRatio"
            />
            <span class="w-9 shrink-0 font-mono text-[10.5px] tabular text-faint">{{ formatTime(player.duration || 0) }}</span>
          </div>
          <div class="flex h-3 items-center justify-center gap-3 font-mono text-[9px] uppercase tracking-[0.12em] text-faint">
            <span v-if="player.loading">Đang tải…</span>
            <span v-else-if="player.buffering" class="text-accent">Buffering…</span>
            <span v-else-if="player.error" class="text-danger">{{ player.error }}</span>
            <span v-else>{{ release.bpm }} BPM · {{ release.key }}</span>
          </div>
        </div>

        <div class="flex items-center justify-end gap-1.5">
          <button
            type="button"
            class="grid h-9 w-9 place-items-center rounded-full transition-colors hover:text-text"
            :class="player.shuffle ? 'text-accent' : 'text-muted'"
            :aria-label="player.shuffle ? 'Tắt shuffle' : 'Bật shuffle'"
            @click="player.toggleShuffle()"
          >
            <Shuffle :size="15" />
          </button>
          <button
            type="button"
            class="grid h-9 w-9 place-items-center rounded-full transition-colors hover:text-text"
            :class="player.repeat !== 'off' ? 'text-accent' : 'text-muted'"
            :aria-label="`Repeat: ${player.repeat}`"
            @click="player.cycleRepeat()"
          >
            <Repeat1 v-if="player.repeat === 'one'" :size="15" />
            <Repeat v-else :size="15" />
          </button>
          <button
            type="button"
            class="hidden h-9 w-9 place-items-center rounded-full text-muted transition-colors hover:text-text lg:grid"
            aria-label="Lời bài hát"
            @click="openLyrics"
          >
            <Mic :size="16" />
          </button>
          <button
            type="button"
            class="grid h-9 w-9 place-items-center rounded-full transition-colors hover:text-text"
            :class="player.queueOpen ? 'text-accent' : 'text-muted'"
            aria-label="Hàng đợi"
            @click="player.setQueueOpen(!player.queueOpen)"
          >
            <ListMusic :size="17" />
          </button>
          <div class="hidden items-center gap-2 xl:flex">
            <button type="button" class="grid h-9 w-9 place-items-center rounded-full text-muted transition-colors hover:text-text" :aria-label="player.muted ? 'Bật tiếng' : 'Tắt tiếng'" @click="player.toggleMute()">
              <VolumeX v-if="player.muted || player.volume === 0" :size="16" />
              <Volume2 v-else :size="16" />
            </button>
            <input
              class="vol w-20"
              type="range"
              min="0"
              max="1"
              step="0.01"
              :value="player.muted ? 0 : player.volume"
              aria-label="Âm lượng"
              @input="onVolumeInput"
            />
          </div>
          <button
            type="button"
            class="grid h-9 w-9 place-items-center rounded-full text-muted transition-colors hover:text-text"
            aria-label="Mở Now Playing"
            @click="player.openNowPlaying()"
          >
            <Maximize2 :size="16" />
          </button>
        </div>
      </div>
    </footer>

    <!-- Mobile mini player -->
    <div class="fixed inset-x-0 bottom-0 z-40 px-3 pb-[max(10px,env(safe-area-inset-bottom))] md:hidden">
      <div class="relative overflow-hidden rounded-[18px] border border-line/70 bg-surface/95 shadow-2xl backdrop-blur-xl">
        <div class="absolute inset-x-0 top-0 h-[2px] bg-line/60">
          <div class="h-full bg-accent transition-[width] duration-200" :style="{ width: `${progress * 100}%` }" />
        </div>
        <div class="flex items-center gap-3 p-2.5">
          <button type="button" class="h-11 w-11 shrink-0 overflow-hidden rounded-[6px]" aria-label="Mở Now Playing" @click="player.openNowPlaying()">
            <Cover :release="release" />
          </button>
          <button type="button" class="min-w-0 flex-1 text-left" @click="player.openNowPlaying()">
            <div class="truncate font-display text-[14px] font-semibold leading-tight">{{ release.title }}</div>
            <div class="mt-0.5 truncate text-[12px] text-muted">{{ versionLine }}</div>
          </button>
          <button
            type="button"
            class="grid h-11 w-11 place-items-center rounded-full text-text"
            :aria-label="player.playing ? 'Tạm dừng' : 'Phát'"
            @click.stop="player.togglePlay()"
          >
            <Pause v-if="player.playing" :size="21" fill="currentColor" />
            <Play v-else :size="21" fill="currentColor" class="ml-0.5" />
          </button>
          <button type="button" class="grid h-11 w-11 place-items-center rounded-full text-muted" aria-label="Bài tiếp theo" @click.stop="player.next()">
            <SkipForward :size="19" fill="currentColor" />
          </button>
        </div>
      </div>
    </div>

    <!-- Error toast -->
    <div
      v-if="player.error"
      class="fixed bottom-[168px] left-1/2 z-50 flex w-[calc(100%-32px)] max-w-md -translate-x-1/2 items-center justify-between gap-3 rounded-xl border border-danger/35 bg-surface px-4 py-3 text-[12.5px] text-danger shadow-2xl md:bottom-[104px] md:left-auto md:right-5 md:translate-x-0"
      role="alert"
    >
      <span>{{ player.error }}</span>
      <button type="button" class="shrink-0 rounded-full border border-danger/40 px-3 py-1 font-mono text-[10px] uppercase tracking-[0.1em] text-text hover:border-danger" @click="player.retry()">
        Thử lại
      </button>
    </div>
  </template>
</template>
