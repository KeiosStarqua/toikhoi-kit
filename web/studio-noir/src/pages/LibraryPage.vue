<script setup lang="ts">
import { computed } from "vue";
import { Heart, Pause, Play, Sparkles } from "lucide-vue-next";
import Cover from "../components/Cover.vue";
import { getPlayable, releases } from "../data";
import { formatTime } from "../lib/format";
import { hrefFor } from "../lib/route";
import { player } from "../store/player";
import { library } from "../store/library";

const favoriteReleases = computed(() => releases.filter((release) => library.favorites.includes(release.id)));
const recentItems = computed(() =>
  library.recent
    .map((key) => getPlayable(key))
    .filter((item): item is NonNullable<typeof item> => Boolean(item)),
);

function removeFavorite(releaseId: string) {
  library.toggleFavorite(releaseId);
}
</script>

<template>
  <div class="animate-fade-rise">
    <header class="border-b border-line/70 pb-8">
      <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
        <span class="h-px w-9 bg-accent/60" />
        Your library
      </div>
      <h1 class="mt-4 font-display text-[clamp(48px,7vw,84px)] font-bold leading-[0.9] tracking-[-0.065em]">Thư viện</h1>
      <p class="mt-3 max-w-lg text-[14px] leading-relaxed text-muted">
        Những bài hát bạn yêu thích và lịch sử nghe gần đây được lưu ngay trên thiết bị này.
      </p>
    </header>

    <section class="pt-9">
      <div class="flex items-center justify-between">
        <h2 class="font-display text-[25px] font-semibold tracking-[-0.04em] md:text-[30px]">Yêu thích</h2>
        <span class="font-mono text-[10px] text-faint">{{ favoriteReleases.length }} release</span>
      </div>
      <div v-if="favoriteReleases.length" class="mt-5 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
        <a
          v-for="release in favoriteReleases"
          :key="release.id"
          :href="hrefFor({ name: 'release', releaseId: release.id })"
          class="group flex gap-4 rounded-2xl border border-line/70 bg-surface/40 p-3 transition-colors hover:border-accent/50"
        >
          <div class="aspect-square w-24 shrink-0 overflow-hidden rounded-[6px]">
            <Cover :release="release" />
          </div>
          <div class="min-w-0 flex-1 py-1">
            <div class="font-mono text-[10px] uppercase tracking-[0.13em] text-faint">{{ release.type }} · {{ release.year }}</div>
            <div class="mt-1 font-display text-[21px] font-semibold leading-tight tracking-[-0.03em] group-hover:text-accent">{{ release.title }}</div>
            <div class="mt-1 text-[12.5px] text-muted">{{ release.artist }}</div>
            <button
              type="button"
              class="mt-3 inline-flex items-center gap-1.5 text-[11.5px] text-muted hover:text-accent"
              @click.prevent="removeFavorite(release.id)"
            >
              <Heart :size="13" class="fill-accent text-accent" />
              Bỏ yêu thích
            </button>
          </div>
        </a>
      </div>
      <div v-else class="mt-5 rounded-2xl border border-dashed border-line/80 px-6 py-10 text-center">
        <Heart :size="22" class="mx-auto text-faint" />
        <p class="mt-3 text-[14px] text-muted">Chưa có bản phát hành nào được yêu thích.</p>
        <a :href="hrefFor({ name: 'releases' })" class="mt-4 inline-flex h-10 items-center gap-2 rounded-full border border-line px-4 text-[12.5px] text-text hover:border-accent/60">
          Khám phá releases
        </a>
      </div>
    </section>

    <section class="mt-12 border-t border-line/70 pt-9">
      <div class="flex items-center justify-between">
        <h2 class="font-display text-[25px] font-semibold tracking-[-0.04em] md:text-[30px]">Nghe gần đây</h2>
        <span class="font-mono text-[10px] text-faint">{{ recentItems.length }} phiên bản</span>
      </div>
      <div v-if="recentItems.length" class="mt-4 divide-y divide-line/70 border-y border-line/70">
        <div v-for="item in recentItems" :key="item.key" class="flex items-center gap-4 py-3.5">
          <button
            type="button"
            class="relative h-14 w-14 shrink-0 overflow-hidden rounded-[6px]"
            :aria-label="`Phát ${item.version.title}`"
            @click="item.key === player.currentKey ? player.togglePlay() : player.playKey(item.key)"
          >
            <Cover :release="item.release" />
            <span class="absolute inset-0 grid place-items-center bg-black/35 opacity-0 transition-opacity hover:opacity-100">
              <Pause v-if="item.key === player.currentKey && player.playing" :size="18" fill="white" class="text-white" />
              <Play v-else :size="18" fill="white" class="text-white" />
            </span>
          </button>
          <div class="min-w-0 flex-1">
            <div class="truncate font-display text-[16px] font-semibold tracking-[-0.02em]" :class="item.key === player.currentKey ? 'text-accent' : ''">
              {{ item.release.title }} — {{ item.version.id }} · {{ item.version.title }}
            </div>
            <div class="mt-0.5 truncate font-mono text-[10.5px] text-faint">
              {{ item.release.artist }} · {{ item.version.duration ?? item.release.duration ?? formatTime(0) }}
            </div>
          </div>
          <button
            type="button"
            class="grid h-10 w-10 place-items-center rounded-full border border-line text-text transition-colors hover:border-accent/60"
            :aria-label="`Phát ${item.version.title}`"
            @click="item.key === player.currentKey ? player.togglePlay() : player.playKey(item.key)"
          >
            <Pause v-if="item.key === player.currentKey && player.playing" :size="15" fill="currentColor" />
            <Play v-else :size="15" fill="currentColor" />
          </button>
        </div>
      </div>
      <div v-else class="mt-5 rounded-2xl border border-dashed border-line/80 px-6 py-10 text-center">
        <Sparkles :size="22" class="mx-auto text-faint" />
        <p class="mt-3 text-[14px] text-muted">Chưa có lịch sử nghe. Chọn một phiên bản để bắt đầu.</p>
        <a :href="hrefFor({ name: 'releases' })" class="mt-4 inline-flex h-10 items-center gap-2 rounded-full border border-line px-4 text-[12.5px] text-text hover:border-accent/60">
          Đi tới Releases
        </a>
      </div>
    </section>
  </div>
</template>
