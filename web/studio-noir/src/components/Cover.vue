<script setup lang="ts">
import type { StudioRelease } from "../types";

defineProps<{ release: StudioRelease; rounded?: string }>();
</script>

<template>
  <div class="relative h-full w-full overflow-hidden bg-elevated">
    <img
      v-if="release.artwork"
      :src="release.artwork"
      :alt="`${release.title} — ${release.artist}`"
      class="h-full w-full object-cover"
      loading="lazy"
      draggable="false"
    />
    <div
      v-else
      class="relative flex h-full w-full flex-col justify-between overflow-hidden p-[8%]"
      :style="{
        background: `radial-gradient(120% 100% at 72% 16%, color-mix(in srgb, ${release.accent ?? '#739F8E'} 42%, transparent), transparent 58%), linear-gradient(145deg, #17241f, #090d0b)`,
      }"
    >
      <div class="absolute right-[12%] top-[14%] h-[38%] w-[38%] rounded-full bg-[#f6f2de]/85 blur-[0.5px]" />
      <div class="absolute -bottom-[22%] left-[-12%] h-[46%] w-[130%] rounded-[50%] bg-[#0b1310]/90" />
      <span class="relative z-10 font-mono text-[clamp(8px,2.2vw,12px)] font-semibold uppercase tracking-[0.28em] text-[#f6f2de]/80">
        {{ release.artist }}
      </span>
      <span class="relative z-10 font-display text-[clamp(22px,8vw,56px)] font-bold leading-[0.92] tracking-[-0.055em] text-[#f6f2de]">
        {{ release.title }}
      </span>
    </div>
  </div>
</template>
