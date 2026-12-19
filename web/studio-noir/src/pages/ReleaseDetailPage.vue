<script setup lang="ts">
import { computed, ref } from "vue";
import {
  ArrowUpRight,
  BookOpen,
  Check,
  GitCompareArrows,
  Heart,
  Mic,
  Pause,
  Play,
  Share2,
  Users,
} from "lucide-vue-next";
import Cover from "../components/Cover.vue";
import VersionRow from "../components/VersionRow.vue";
import { getFeaturedVersion, versionKey } from "../data";
import { hrefFor } from "../lib/route";
import { player } from "../store/player";
import { library } from "../store/library";
import type { StudioRelease } from "../types";

const props = defineProps<{ release: StudioRelease }>();

const featured = computed(() => getFeaturedVersion(props.release));
const featuredKey = computed(() => (featured.value ? versionKey(props.release.id, featured.value.id) : ""));
const isFeaturedActive = computed(() => player.currentKey === featuredKey.value);
const isPlayingFeatured = computed(() => isFeaturedActive.value && player.playing);
const isFavorite = computed(() => library.favorites.includes(props.release.id));
const compareHref = computed(() => hrefFor({ name: "compare", releaseId: props.release.id }));
const copied = ref(false);

function playFeatured() {
  if (!featured.value?.audio) return;
  if (isFeaturedActive.value) player.togglePlay();
  else player.playKey(featuredKey.value);
}

async function share() {
  try {
    await navigator.clipboard.writeText(window.location.href);
    copied.value = true;
    window.setTimeout(() => {
      copied.value = false;
    }, 1800);
  } catch {
    copied.value = false;
  }
}
</script>

<template>
  <div class="animate-fade-rise">
    <div class="mb-7 flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em] text-faint">
      <a href="#/releases" class="transition-colors hover:text-muted">Releases</a>
      <span>/</span>
      <span class="text-muted">{{ release.title }}</span>
    </div>

    <header class="grid grid-cols-1 items-end gap-8 pb-10 md:grid-cols-[minmax(210px,280px)_minmax(0,1fr)] md:gap-10">
      <div class="w-full max-w-[280px]">
        <div class="aspect-square overflow-hidden rounded-[8px] cover-shadow">
          <Cover :release="release" />
        </div>
      </div>
      <div class="min-w-0">
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-accent">
          {{ release.type }} · {{ release.year }}
        </div>
        <h1 class="mt-3 font-display text-[clamp(48px,7vw,88px)] font-bold leading-[0.88] tracking-[-0.065em]">
          {{ release.title }}
        </h1>
        <p class="mt-2 font-display text-[19px] font-medium tracking-[-0.02em] text-muted">{{ release.artist }} — {{ release.description }}</p>
        <p v-if="release.story" class="mt-4 max-w-2xl text-[14px] leading-relaxed text-muted/85">{{ release.story }}</p>

        <div class="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 font-mono text-[11px] text-faint">
          <span v-if="release.bpm">{{ release.bpm }} BPM</span>
          <span v-if="release.key">{{ release.key }}</span>
          <span v-if="release.duration">{{ release.duration }}</span>
          <span v-if="release.releaseDate">{{ release.releaseDate }}</span>
          <span>{{ release.versions.length }} phiên bản</span>
        </div>

        <div class="mt-7 flex flex-wrap items-center gap-2.5">
          <button
            v-if="featured"
            type="button"
            class="inline-flex h-11 items-center gap-2 rounded-full bg-accent px-5 font-display text-[13.5px] font-semibold text-on-accent transition-all hover:brightness-105 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45"
            :disabled="!featured.audio"
            @click="playFeatured"
          >
            <Pause v-if="isPlayingFeatured" :size="16" fill="currentColor" />
            <Play v-else :size="16" fill="currentColor" />
            {{ isPlayingFeatured ? "Tạm dừng" : `Phát ${featured.id}` }}
          </button>
          <a
            :href="compareHref"
            class="inline-flex h-11 items-center gap-2 rounded-full border border-line px-5 text-[13px] font-medium transition-colors hover:border-accent/60 hover:bg-text/[0.035]"
          >
            <GitCompareArrows :size="15" />
            So sánh
          </a>
          <button
            type="button"
            class="grid h-11 w-11 place-items-center rounded-full border border-line transition-colors hover:border-accent/60"
            :aria-label="isFavorite ? 'Bỏ yêu thích' : 'Thêm vào yêu thích'"
            @click="library.toggleFavorite(release.id)"
          >
            <Heart :size="16" :class="isFavorite ? 'fill-accent text-accent' : 'text-muted'" />
          </button>
          <button
            type="button"
            class="inline-flex h-11 items-center gap-2 rounded-full border border-line px-4 text-[12.5px] text-muted transition-colors hover:border-accent/60 hover:text-text"
            @click="share"
          >
            <component :is="copied ? Check : Share2" :size="15" />
            {{ copied ? "Đã copy" : "Chia sẻ" }}
          </button>
        </div>
      </div>
    </header>

    <section class="border-t border-line/70 pt-9">
      <div class="flex items-end justify-between gap-4">
        <div>
          <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Version timeline</div>
          <h2 class="mt-1.5 font-display text-[28px] font-semibold tracking-[-0.04em] md:text-[34px]">Các phiên bản</h2>
        </div>
        <span class="pb-1 font-mono text-[10px] text-faint">{{ release.versions.length }} bản thu</span>
      </div>
      <div class="mt-3">
        <VersionRow
          v-for="(version, index) in release.versions"
          :key="version.id"
          :release="release"
          :version="version"
          :index="index"
          :show-description="true"
        />
      </div>
    </section>

    <section class="mt-12 grid grid-cols-1 gap-px overflow-hidden rounded-2xl border border-line/70 bg-line/70 md:grid-cols-3">
      <a :href="hrefFor({ name: 'lyrics', releaseId: release.id })" class="group bg-canvas/85 p-6 transition-colors hover:bg-surface">
        <Mic :size="18" class="text-accent" />
        <h3 class="mt-4 font-display text-[19px] font-semibold tracking-[-0.025em]">Lời bài hát</h3>
        <p class="mt-1.5 text-[13px] leading-relaxed text-muted">{{ release.lyrics.length }} dòng lời đồng bộ theo thời gian thực.</p>
        <span class="mt-4 inline-flex items-center gap-1 text-[12px] text-muted group-hover:text-accent">
          Xem lời <ArrowUpRight :size="13" />
        </span>
      </a>
      <a :href="hrefFor({ name: 'credits', releaseId: release.id })" class="group bg-canvas/85 p-6 transition-colors hover:bg-surface">
        <Users :size="18" class="text-accent" />
        <h3 class="mt-4 font-display text-[19px] font-semibold tracking-[-0.025em]">Credits</h3>
        <p class="mt-1.5 text-[13px] leading-relaxed text-muted">{{ release.credits.length }} vai trò trong quá trình sản xuất.</p>
        <span class="mt-4 inline-flex items-center gap-1 text-[12px] text-muted group-hover:text-accent">
          Xem credits <ArrowUpRight :size="13" />
        </span>
      </a>
      <a :href="hrefFor({ name: 'notes', releaseId: release.id })" class="group bg-canvas/85 p-6 transition-colors hover:bg-surface">
        <BookOpen :size="18" class="text-accent" />
        <h3 class="mt-4 font-display text-[19px] font-semibold tracking-[-0.025em]">Production notes</h3>
        <p class="mt-1.5 text-[13px] leading-relaxed text-muted">{{ release.notes.length }} ghi chú về cách bài hát được dựng và mix.</p>
        <span class="mt-4 inline-flex items-center gap-1 text-[12px] text-muted group-hover:text-accent">
          Đọc ghi chú <ArrowUpRight :size="13" />
        </span>
      </a>
    </section>
  </div>
</template>
