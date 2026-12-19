<script setup lang="ts">
import { ArrowLeft, ExternalLink } from "lucide-vue-next";
import Cover from "../components/Cover.vue";
import { hrefFor } from "../lib/route";
import type { StudioRelease } from "../types";

defineProps<{ release: StudioRelease }>();
</script>

<template>
  <div class="animate-fade-rise">
    <div class="mb-7 flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em] text-faint">
      <a :href="hrefFor({ name: 'release', releaseId: release.id })" class="inline-flex items-center gap-1.5 transition-colors hover:text-muted">
        <ArrowLeft :size="12" />
        {{ release.title }}
      </a>
      <span>/</span>
      <span class="text-muted">Credits</span>
    </div>

    <header class="border-b border-line/70 pb-7">
      <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
        <span class="h-px w-9 bg-accent/60" />
        Credits
      </div>
      <h1 class="mt-3 font-display text-[clamp(42px,6vw,72px)] font-bold leading-[0.9] tracking-[-0.06em]">
        Những người làm nên {{ release.title }}
      </h1>
      <p class="mt-3 max-w-xl text-[14px] leading-relaxed text-muted">{{ release.story }}</p>
    </header>

    <div class="mt-8 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(180px,220px)_minmax(0,1fr)] lg:gap-14">
      <div class="aspect-square w-36 overflow-hidden rounded-[8px] cover-shadow lg:w-full">
        <Cover :release="release" />
      </div>
      <div>
        <div class="divide-y divide-line/70 border-y border-line/70">
          <div v-for="credit in release.credits" :key="`${credit.role}-${credit.name}`" class="grid grid-cols-1 gap-1 py-4 sm:grid-cols-[minmax(140px,0.34fr)_minmax(0,1fr)] sm:gap-6">
            <div class="font-mono text-[10px] uppercase tracking-[0.14em] text-faint sm:pt-1">{{ credit.role }}</div>
            <div class="font-display text-[21px] font-medium tracking-[-0.03em]">{{ credit.name }}</div>
          </div>
        </div>

        <div v-if="release.links.length" class="mt-8">
          <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Links</div>
          <div class="mt-3 flex flex-wrap gap-2">
            <a
              v-for="link in release.links"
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
      </div>
    </div>
  </div>
</template>
