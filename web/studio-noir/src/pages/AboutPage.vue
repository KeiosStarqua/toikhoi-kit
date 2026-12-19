<script setup lang="ts">
import { computed } from "vue";
import { ArrowUpRight, ExternalLink } from "lucide-vue-next";
import Cover from "../components/Cover.vue";
import { brandName, releases, site } from "../data";
import { hrefFor } from "../lib/route";

const release = computed(() => releases[0]);
const totalVersions = computed(() => releases.reduce((sum, item) => sum + item.versions.length, 0));
const totalNotes = computed(() => releases.reduce((sum, item) => sum + item.notes.length, 0));
const featured = computed(() => (release.value ? release.value : null));
const tagline = computed(() => site.subtitle || featured.value?.subtitle || "A journey through sound.");
const bio = computed(
  () =>
    site.about ||
    (featured.value
      ? `${featured.value.artist} xây dựng âm nhạc như một quá trình có thể quan sát được: từng phiên bản của một bài hát được lưu lại, so sánh và kể lại câu chuyện của nó. ${brandName} là nơi để nghe hành trình đó — không chỉ nghe bản cuối cùng.`
      : ""),
);
const aboutNote = computed(
  () =>
    site.aboutNote ||
    "Một release platform tĩnh dành cho những bài hát có nhiều phiên bản. Persistent player, A/B comparison giữ nguyên vị trí phát, lyrics đồng bộ và production notes — tất cả không cần backend hay tài khoản.",
);
const highlights = computed(() =>
  site.highlights?.length
    ? site.highlights
    : ["Noir palette", "Artwork-driven accent", "Local library"],
);
</script>

<template>
  <div v-if="featured" class="animate-fade-rise">
    <header class="grid grid-cols-1 items-center gap-10 border-b border-line/70 pb-12 pt-2 lg:grid-cols-[minmax(0,1fr)_minmax(170px,300px)] lg:gap-16">
      <div>
        <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
          <span class="h-px w-9 bg-accent/60" />
          Artist profile
        </div>
        <h1 class="mt-4 font-display text-[clamp(58px,9vw,112px)] font-bold leading-[0.84] tracking-[-0.075em]">
          {{ featured.artist }}
        </h1>
        <p class="mt-5 max-w-2xl font-display text-[clamp(19px,2vw,26px)] font-medium leading-tight tracking-[-0.03em] text-text/85">
          {{ tagline }}
        </p>
        <p class="mt-4 max-w-2xl text-[14px] leading-relaxed text-muted">
          {{ bio }}
        </p>
        <a :href="hrefFor({ name: 'release', releaseId: featured.id })" class="mt-6 inline-flex items-center gap-2 rounded-full bg-accent px-5 py-3 font-display text-[13px] font-semibold text-on-accent transition-all hover:brightness-105">
          Nghe {{ featured.title }}
          <ArrowUpRight :size="15" />
        </a>
      </div>
      <div class="mx-auto w-full max-w-[280px] lg:mx-0 lg:justify-self-end">
        <div class="aspect-square overflow-hidden rounded-[8px] cover-shadow">
          <Cover :release="featured" />
        </div>
      </div>
    </header>

    <section class="grid grid-cols-3 gap-px overflow-hidden border-b border-line/70 bg-line/70">
      <div class="bg-canvas px-4 py-6 md:px-6">
        <div class="font-display text-[34px] font-semibold leading-none tracking-[-0.05em] md:text-[46px]">{{ releases.length }}</div>
        <div class="mt-2 font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Releases</div>
      </div>
      <div class="bg-canvas px-4 py-6 md:px-6">
        <div class="font-display text-[34px] font-semibold leading-none tracking-[-0.05em] md:text-[46px]">{{ totalVersions }}</div>
        <div class="mt-2 font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Versions</div>
      </div>
      <div class="bg-canvas px-4 py-6 md:px-6">
        <div class="font-display text-[34px] font-semibold leading-none tracking-[-0.05em] md:text-[46px]">{{ totalNotes }}</div>
        <div class="mt-2 font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Production notes</div>
      </div>
    </section>

    <section class="grid grid-cols-1 gap-10 pt-10 lg:grid-cols-2">
      <div>
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Links</div>
        <div class="mt-4 flex flex-wrap gap-2">
          <a
            v-for="link in featured.links"
            :key="link.url"
            :href="link.url"
            target="_blank"
            rel="noreferrer"
            class="inline-flex h-10 items-center gap-2 rounded-full border border-line px-4 text-[12.5px] text-muted transition-colors hover:border-accent/60 hover:text-text"
          >
            {{ link.label }}
            <ExternalLink :size="13" />
          </a>
        </div>
      </div>
      <div>
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">About {{ brandName }}</div>
        <p class="mt-3 max-w-xl text-[13.5px] leading-relaxed text-muted">
          {{ aboutNote }}
        </p>
        <div class="mt-4 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[10px] uppercase tracking-[0.12em] text-faint">
          <span v-for="item in highlights" :key="item">{{ item }}</span>
        </div>
      </div>
    </section>
  </div>
</template>
