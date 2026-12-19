<script setup lang="ts">
import { ArrowUpRight, Disc3 } from "lucide-vue-next";
import { getFeaturedVersion, releases } from "../data";
import { hrefFor } from "../lib/route";
import Cover from "../components/Cover.vue";

function latestLabel(release: (typeof releases)[number]): string {
  const featured = getFeaturedVersion(release);
  return featured ? `${featured.id} — ${featured.title}` : "Chưa có phiên bản";
}
</script>

<template>
  <div class="animate-fade-rise">
    <header class="border-b border-line/70 pb-8">
      <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
        <span class="h-px w-9 bg-accent/60" />
        Catalog
      </div>
      <h1 class="mt-4 font-display text-[clamp(48px,7vw,84px)] font-bold leading-[0.9] tracking-[-0.065em]">Releases</h1>
      <p class="mt-3 max-w-lg text-[14px] leading-relaxed text-muted">
        Mỗi bài hát là một dòng thời gian: nhiều phiên bản, nhiều quyết định mix, một câu chuyện sản xuất.
      </p>
    </header>

    <div v-if="!releases.length" class="py-20 text-center text-muted">Chưa có bản phát hành nào.</div>

    <div class="divide-y divide-line/70">
      <a
        v-for="release in releases"
        :key="release.id"
        :href="hrefFor({ name: 'release', releaseId: release.id })"
        class="group grid grid-cols-1 items-center gap-6 py-8 md:grid-cols-[240px_minmax(0,1fr)_auto] md:gap-10 md:py-10"
      >
        <div class="aspect-square w-full max-w-[240px] overflow-hidden rounded-[8px] cover-shadow transition-transform duration-300 group-hover:scale-[1.015]">
          <Cover :release="release" />
        </div>
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-2.5 font-mono text-[10px] uppercase tracking-[0.15em] text-muted">
            <span>{{ release.type }}</span>
            <span class="h-1 w-1 rounded-full bg-faint" />
            <span>{{ release.year }}</span>
            <span class="h-1 w-1 rounded-full bg-faint" />
            <span>{{ release.versions.length }} phiên bản</span>
          </div>
          <h2 class="mt-2 font-display text-[38px] font-semibold leading-none tracking-[-0.055em] transition-colors group-hover:text-accent md:text-[52px]">
            {{ release.title }}
          </h2>
          <p class="mt-2 text-[14px] text-muted">{{ release.artist }}</p>
          <p class="mt-4 max-w-xl text-[14px] leading-relaxed text-muted/85">{{ release.story }}</p>
          <div class="mt-5 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-faint">
            <span class="text-muted">{{ latestLabel(release) }}</span>
            <span v-if="release.bpm">{{ release.bpm }} BPM</span>
            <span v-if="release.key">{{ release.key }}</span>
            <span v-if="release.duration">{{ release.duration }}</span>
          </div>
        </div>
        <div class="flex items-center gap-2 text-muted transition-colors group-hover:text-accent md:pr-2">
          <Disc3 :size="18" />
          <ArrowUpRight :size="20" class="transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" />
        </div>
      </a>
    </div>
  </div>
</template>
