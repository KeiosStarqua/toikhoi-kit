<script setup lang="ts">
import { ArrowLeft, BookOpen } from "lucide-vue-next";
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
      <span class="text-muted">Production notes</span>
    </div>

    <header class="border-b border-line/70 pb-8">
      <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
        <span class="h-px w-9 bg-accent/60" />
        Behind the sound
      </div>
      <h1 class="mt-3 max-w-3xl font-display text-[clamp(42px,6vw,72px)] font-bold leading-[0.9] tracking-[-0.06em]">
        Production notes
      </h1>
      <p class="mt-3 max-w-2xl text-[14px] leading-relaxed text-muted">
        Nhật ký sản xuất của {{ release.title }} — từ vocal gốc, vòng hợp âm và arrangement đến những lần mix, plugin chain và phiên bản cuối cùng.
      </p>
    </header>

    <div class="mt-8 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(190px,230px)_minmax(0,760px)] lg:gap-16">
      <aside class="lg:sticky lg:top-8 lg:self-start">
        <div class="aspect-square w-36 overflow-hidden rounded-[8px] cover-shadow lg:w-full">
          <Cover :release="release" />
        </div>
        <div class="mt-4 flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
          <BookOpen :size="13" class="text-accent" />
          {{ release.notes.length }} ghi chú
        </div>
        <nav class="mt-5 hidden flex-col gap-2 lg:flex" aria-label="Mục lục ghi chú">
          <a
            v-for="(note, index) in release.notes"
            :key="note.title"
            :href="`#note-${index + 1}`"
            class="text-[12px] leading-snug text-muted transition-colors hover:text-accent"
          >
            {{ String(index + 1).padStart(2, "0") }} · {{ note.title }}
          </a>
        </nav>
      </aside>

      <div class="min-w-0">
        <article
          v-for="(note, index) in release.notes"
          :id="`note-${index + 1}`"
          :key="note.title"
          class="scroll-mt-8 border-b border-line/70 py-8 first:pt-0 last:border-b-0"
        >
          <div class="flex flex-wrap items-center gap-3 font-mono text-[10px] uppercase tracking-[0.14em]">
            <span class="text-accent">{{ String(index + 1).padStart(2, "0") }}</span>
            <span v-if="note.date" class="text-faint">{{ note.date }}</span>
          </div>
          <h2 class="mt-3 font-display text-[28px] font-semibold leading-tight tracking-[-0.04em] md:text-[34px]">{{ note.title }}</h2>
          <p class="mt-4 text-[15px] leading-[1.8] text-muted/90">{{ note.body }}</p>
        </article>
      </div>
    </div>
  </div>
</template>
