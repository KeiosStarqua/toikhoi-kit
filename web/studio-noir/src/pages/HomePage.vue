<script setup lang="ts">
import { computed } from "vue";
import { ArrowRight, GitCompareArrows, Pause, Play, Sparkles } from "lucide-vue-next";
import { getFeaturedVersion, releases, versionKey } from "../data";
import { hrefFor } from "../lib/route";
import { player } from "../store/player";
import Cover from "../components/Cover.vue";
import VersionRow from "../components/VersionRow.vue";

const release = computed(() => releases.find((item) => item.versions.length > 0) ?? releases[0]);
const featured = computed(() => (release.value ? getFeaturedVersion(release.value) : undefined));
const featuredKey = computed(() => (release.value && featured.value ? versionKey(release.value.id, featured.value.id) : ""));
const otherReleases = computed(() => releases.filter((item) => item.id !== release.value?.id));
const isFeaturedActive = computed(() => player.currentKey === featuredKey.value);
const isPlayingFeatured = computed(() => isFeaturedActive.value && player.playing);

const releaseHref = computed(() => (release.value ? hrefFor({ name: "release", releaseId: release.value.id }) : "#/"));
const compareHref = computed(() => (release.value ? hrefFor({ name: "compare", releaseId: release.value.id }) : "#/"));
const notesHref = computed(() => (release.value ? hrefFor({ name: "notes", releaseId: release.value.id }) : "#/"));

function playFeatured() {
  if (!featuredKey.value || !featured.value?.audio) return;
  if (isFeaturedActive.value) player.togglePlay();
  else player.playKey(featuredKey.value);
}
</script>

<template>
  <div v-if="release && featured" class="animate-fade-rise">
    <section class="grid grid-cols-1 items-center gap-10 pb-14 pt-2 lg:min-h-[calc(100vh-270px)] lg:grid-cols-[minmax(0,1.08fr)_minmax(0,0.92fr)] lg:gap-14">
      <div class="order-2 lg:order-1">
        <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
          <span class="h-px w-9 bg-accent/60" />
          Featured release
        </div>
        <h1 class="mt-5 font-display text-[clamp(62px,9vw,118px)] font-bold leading-[0.84] tracking-[-0.075em] text-balance">
          {{ release.title }}
        </h1>
        <p class="mt-5 max-w-xl font-display text-[clamp(20px,2.2vw,28px)] font-medium leading-tight tracking-[-0.03em] text-text/85">
          {{ release.description }}
        </p>
        <p v-if="release.story" class="mt-4 max-w-xl text-[14px] leading-relaxed text-muted">
          {{ release.story }}
        </p>

        <div class="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 font-mono text-[11px] uppercase tracking-[0.1em] text-faint">
          <span class="text-muted">{{ release.artist }}</span>
          <span class="h-1 w-1 rounded-full bg-faint/60" />
          <span>{{ release.type }}</span>
          <span class="h-1 w-1 rounded-full bg-faint/60" />
          <span>{{ release.year }}</span>
          <span class="h-1 w-1 rounded-full bg-faint/60" />
          <span>{{ release.bpm }} BPM</span>
          <span class="h-1 w-1 rounded-full bg-faint/60" />
          <span>{{ release.key }}</span>
        </div>

        <div class="mt-8 flex flex-wrap items-center gap-3">
          <button
            type="button"
            class="inline-flex h-12 items-center gap-2.5 rounded-full bg-accent px-6 font-display text-[14px] font-semibold tracking-[-0.01em] text-on-accent transition-all duration-150 hover:brightness-105 active:scale-[0.98]"
            @click="playFeatured"
          >
            <Pause v-if="isPlayingFeatured" :size="17" fill="currentColor" />
            <Play v-else :size="17" fill="currentColor" />
            {{ isPlayingFeatured ? "Tạm dừng" : `Phát ${featured.id}` }}
          </button>
          <a
            :href="compareHref"
            class="inline-flex h-12 items-center gap-2 rounded-full border border-line px-5 text-[13.5px] font-medium text-text transition-colors hover:border-accent/60 hover:bg-text/[0.035]"
          >
            <GitCompareArrows :size="16" />
            So sánh bản mix
          </a>
          <a
            :href="releaseHref"
            class="group inline-flex h-12 items-center gap-2 rounded-full px-3 text-[13.5px] text-muted transition-colors hover:text-text"
          >
            Xem release
            <ArrowRight :size="15" class="transition-transform group-hover:translate-x-0.5" />
          </a>
        </div>
      </div>

      <div class="order-1 flex items-center justify-center lg:order-2">
        <div class="relative w-full max-w-[510px] px-4 sm:px-8 lg:px-0">
          <div class="absolute inset-x-[6%] top-[8%] aspect-square rounded-full bg-black/50 blur-2xl" />
          <div
            class="absolute inset-y-[8%] right-[-5%] aspect-square w-[78%] animate-[spin-slow_32s_linear_infinite] rounded-full opacity-90 shadow-2xl sm:right-[-2%]"
            :style="{
              animationPlayState: isPlayingFeatured ? 'running' : 'paused',
              background:
                'repeating-radial-gradient(circle at 50% 50%, rgba(255,255,255,0.06) 0 1px, transparent 1px 4px), radial-gradient(circle at 50% 50%, transparent 0 27%, var(--accent) 27.5% 30%, transparent 30.5% 39%, rgba(255,255,255,0.12) 39.5% 40%, transparent 40.5% 60%, rgba(0,0,0,0.35) 60% 100%)',
              backgroundColor: '#0c0d0f',
            }"
          />
          <div class="relative aspect-square w-[88%] overflow-hidden rounded-[8px] cover-shadow sm:w-[84%]">
            <Cover :release="release" />
          </div>
          <div class="absolute bottom-3 right-2 hidden items-center gap-2 rounded-full border border-line/70 bg-surface/80 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.13em] text-muted backdrop-blur-md sm:flex">
            <Sparkles :size="12" class="text-accent" />
            {{ release.versions.length }} phiên bản
          </div>
        </div>
      </div>
    </section>

    <section class="border-t border-line/70 pt-10">
      <div class="mb-2 flex items-end justify-between gap-4">
        <div>
          <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Listening history</div>
          <h2 class="mt-1.5 font-display text-[28px] font-semibold tracking-[-0.04em] md:text-[34px]">Hành trình phiên bản</h2>
        </div>
        <a :href="releaseHref" class="shrink-0 pb-1 text-[12.5px] text-muted transition-colors hover:text-accent">Chi tiết release</a>
      </div>
      <div>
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

    <section v-if="otherReleases.length" class="mt-14 border-t border-line/70 pt-10">
      <div class="mb-5 flex items-end justify-between gap-4">
        <div>
          <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Catalog</div>
          <h2 class="mt-1.5 font-display text-[28px] font-semibold tracking-[-0.04em] md:text-[34px]">Latest releases</h2>
        </div>
        <a href="#/releases" class="pb-1 text-[12.5px] text-muted transition-colors hover:text-accent">Tất cả releases</a>
      </div>
      <div class="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
        <a
          v-for="other in otherReleases"
          :key="other.id"
          :href="hrefFor({ name: 'release', releaseId: other.id })"
          class="group"
        >
          <div class="aspect-square overflow-hidden rounded-[8px] cover-shadow transition-transform duration-300 group-hover:scale-[1.015]">
            <Cover :release="other" />
          </div>
          <div class="mt-4 flex items-baseline justify-between gap-3">
            <h3 class="font-display text-[24px] font-semibold leading-none tracking-[-0.04em] transition-colors group-hover:text-accent">{{ other.title }}</h3>
            <span class="font-mono text-[10px] text-faint">{{ other.year }}</span>
          </div>
          <p class="mt-1.5 font-mono text-[10.5px] uppercase tracking-[0.1em] text-muted">{{ other.artist }} · {{ other.versions.length }} phiên bản</p>
        </a>
      </div>
    </section>

    <section class="mt-14 grid grid-cols-1 gap-10 border-t border-line/70 pt-10 lg:grid-cols-[minmax(0,0.72fr)_minmax(0,1.28fr)]">
      <div>
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Behind the sound</div>
        <h2 class="mt-1.5 font-display text-[28px] font-semibold tracking-[-0.04em] md:text-[34px]">Production notes</h2>
        <p class="mt-3 max-w-sm text-[13.5px] leading-relaxed text-muted">
          Nhật ký quá trình phát triển bài hát, từ vocal gốc và vòng hợp âm đến chuỗi plugin trên bản mix cuối.
        </p>
        <a :href="notesHref" class="mt-5 inline-flex items-center gap-2 text-[13px] font-medium text-accent hover:brightness-110">
          Đọc toàn bộ
          <ArrowRight :size="15" />
        </a>
      </div>
      <div>
        <article v-for="(note, index) in release.notes" :key="note.title" class="border-t border-line/70 py-5 first:border-t-0 first:pt-0">
          <div class="flex flex-wrap items-center gap-3">
            <span class="font-mono text-[10px] text-accent">{{ String(index + 1).padStart(2, "0") }}</span>
            <h3 class="font-display text-[19px] font-semibold tracking-[-0.025em]">{{ note.title }}</h3>
            <span v-if="note.date" class="font-mono text-[10px] text-faint">{{ note.date }}</span>
          </div>
          <p class="mt-2 max-w-2xl text-[13.5px] leading-relaxed text-muted">{{ note.body }}</p>
        </article>
      </div>
    </section>
  </div>
</template>
