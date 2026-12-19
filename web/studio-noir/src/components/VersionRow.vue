<script setup lang="ts">
import { computed } from "vue";
import { Play, Pause, GitCompareArrows } from "lucide-vue-next";
import { versionTracks } from "../data";
import { formatLoudness, versionNumberLabel } from "../lib/format";
import { player, selectedTrackFor } from "../store/player";
import type { StudioRelease, StudioVersion } from "../types";

const props = withDefaults(
  defineProps<{
    release: StudioRelease;
    version: StudioVersion;
    index: number;
    showDescription?: boolean;
    showCompare?: boolean;
  }>(),
  { showDescription: true, showCompare: false },
);

const key = computed(() => `${props.release.id}::${props.version.id}`);
const isActive = computed(() => player.currentKey === key.value);
const isPlaying = computed(() => isActive.value && player.playing);
const playable = computed(() => Boolean(props.version.audio));
const tracks = computed(() => versionTracks(props.version));
const selectedTrack = computed(() => selectedTrackFor(key.value, props.version));
const numberLabel = computed(() => versionNumberLabel(props.version.id, props.index));

const emit = defineEmits<{ (event: "compare", version: StudioVersion): void }>();

function toggle() {
  if (!playable.value) return;
  if (isActive.value) {
    player.togglePlay();
  } else {
    player.playKey(key.value);
  }
}

function isCompareSide(side: "A" | "B"): boolean {
  return player.compare.enabled && player.compare[`${side.toLowerCase()}Key` as "aKey" | "bKey"] === key.value;
}
</script>

<template>
  <article
    class="group relative border-t border-line/80 py-5 transition-colors duration-200 first:border-t-0 md:py-6"
    :class="isActive ? 'text-text' : 'text-text/90'"
  >
    <div class="flex items-start gap-4 md:gap-6">
      <div class="w-9 shrink-0 pt-1 font-mono text-[12px] font-medium tracking-[0.04em] md:w-11">
        <span :class="isActive ? 'text-accent' : 'text-faint group-hover:text-muted'">{{ numberLabel }}</span>
      </div>

      <div class="min-w-0 flex-1">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <h3
            class="font-display text-[19px] font-semibold leading-tight tracking-[-0.025em] md:text-[23px]"
            :class="isActive ? 'text-accent' : ''"
          >
            {{ version.title }}
          </h3>
          <span
            v-if="version.badge"
            class="rounded-full px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.12em]"
            :class="version.featured ? 'bg-accent text-on-accent' : 'bg-elevated text-muted'"
          >
            {{ version.badge }}
          </span>
          <span v-if="isPlaying" class="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-accent">
            <span class="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
            Đang phát
          </span>
        </div>
        <p v-if="version.subtitle" class="mt-1 text-[13px] text-muted">{{ version.subtitle }}</p>
        <p v-if="showDescription && version.description" class="mt-2.5 max-w-2xl text-[14px] leading-relaxed text-muted/85">
          {{ version.description }}
        </p>
        <div class="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-faint">
          <span v-if="version.duration">Thời lượng {{ version.duration }}</span>
          <span v-if="version.loudnessLufs != null">{{ formatLoudness(version.loudnessLufs) }}</span>
          <span v-if="version.released">{{ version.released }}</span>
          <span v-if="!playable && version.emptyNote">{{ version.emptyNote }}</span>
        </div>
        <div v-if="tracks.length > 1" class="mt-3 flex flex-wrap items-center gap-2" role="group" :aria-label="`Chọn bản phát cho ${version.title}`">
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
        <div v-if="version.chips?.length" class="mt-3 flex flex-wrap gap-1.5">
          <span
            v-for="chip in version.chips"
            :key="chip"
            class="rounded-md border border-line/80 px-2 py-0.5 font-mono text-[10px] text-muted"
          >
            {{ chip }}
          </span>
        </div>
        <div v-if="showCompare && playable" class="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-full border px-3 font-mono text-[10px] uppercase tracking-[0.1em] transition-colors"
            :class="isCompareSide('A') ? 'border-accent bg-accent text-on-accent' : 'border-line text-muted hover:border-line-strong hover:text-text'"
            @click="emit('compare', version)"
          >
            <GitCompareArrows class="h-3.5 w-3.5" />
            {{ isCompareSide('A') ? 'Đang là A' : 'Đặt làm A' }}
          </button>
        </div>
      </div>

      <div class="flex shrink-0 items-center gap-2 pt-0.5">
        <button
          type="button"
          :disabled="!playable"
          :aria-label="isPlaying ? `Tạm dừng ${version.title}` : `Phát ${version.title}`"
          class="grid h-11 w-11 place-items-center rounded-full border transition-all duration-200 md:h-12 md:w-12"
          :class="[
            playable ? 'cursor-pointer' : 'cursor-not-allowed opacity-35',
            isActive
              ? 'border-accent bg-accent text-on-accent hover:brightness-105'
              : 'border-line bg-surface text-text hover:border-accent/60 hover:bg-elevated',
          ]"
          @click="toggle"
        >
          <Pause v-if="isPlaying" class="h-4.5 w-4.5 fill-current" :size="18" />
          <Play v-else class="ml-0.5" :size="18" fill="currentColor" />
        </button>
      </div>
    </div>
  </article>
</template>
