<script setup lang="ts">
import { computed } from "vue";
import { ArrowLeft, Mic, Pause, Play } from "lucide-vue-next";
import Cover from "../components/Cover.vue";
import LyricsPanel from "../components/LyricsPanel.vue";
import { getFeaturedVersion, versionKey } from "../data";
import { hrefFor } from "../lib/route";
import { player } from "../store/player";
import type { StudioRelease } from "../types";

const props = defineProps<{ release: StudioRelease }>();

const featured = computed(() => getFeaturedVersion(props.release));
const featuredKey = computed(() => (featured.value ? versionKey(props.release.id, featured.value.id) : ""));
const isFeaturedActive = computed(() => player.currentKey === featuredKey.value);
const isPlaying = computed(() => isFeaturedActive.value && player.playing);

function playLatest() {
  if (!featured.value?.audio) return;
  if (isFeaturedActive.value) player.togglePlay();
  else player.playKey(featuredKey.value);
}
</script>

<template>
  <div class="animate-fade-rise">
    <div class="mb-7 flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em] text-faint">
      <a :href="hrefFor({ name: 'release', releaseId: release.id })" class="inline-flex items-center gap-1.5 transition-colors hover:text-muted">
        <ArrowLeft :size="12" />
        {{ release.title }}
      </a>
      <span>/</span>
      <span class="text-muted">Lyrics</span>
    </div>

    <header class="border-b border-line/70 pb-7">
      <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
        <span class="h-px w-9 bg-accent/60" />
        Synced lyrics
      </div>
      <h1 class="mt-3 font-display text-[clamp(42px,6vw,72px)] font-bold leading-[0.9] tracking-[-0.06em]">
        {{ release.title }}
      </h1>
      <p class="mt-2 text-[14px] text-muted">{{ release.artist }} — chạm vào một câu để tua audio tới đúng thời điểm.</p>
    </header>

    <div class="mt-8 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(200px,260px)_minmax(0,1fr)] lg:gap-14">
      <aside class="lg:sticky lg:top-8 lg:self-start">
        <div class="aspect-square w-40 overflow-hidden rounded-[8px] cover-shadow md:w-full md:max-w-[260px]">
          <Cover :release="release" />
        </div>
        <div class="mt-5">
          <div class="font-display text-[21px] font-semibold tracking-[-0.03em]">{{ release.title }}</div>
          <div class="mt-1 text-[13px] text-muted">{{ release.artist }}</div>
          <button
            v-if="featured"
            type="button"
            class="mt-4 inline-flex h-10 items-center gap-2 rounded-full bg-accent px-4 font-display text-[12.5px] font-semibold text-on-accent transition-all hover:brightness-105 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45"
            :disabled="!featured.audio"
            @click="playLatest"
          >
            <Pause v-if="isPlaying" :size="14" fill="currentColor" />
            <Play v-else :size="14" fill="currentColor" />
            {{ isPlaying ? "Tạm dừng" : `Phát ${featured.id}` }}
          </button>
        </div>
        <div class="mt-6 flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.13em] text-faint">
          <Mic :size="13" class="text-accent" />
          {{ release.lyrics.length }} dòng lời
        </div>
      </aside>

      <div class="min-w-0">
        <LyricsPanel :release="release" :show-timestamps="true" />
      </div>
    </div>
  </div>
</template>
