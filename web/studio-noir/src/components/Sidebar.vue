<script setup lang="ts">
import { computed } from "vue";
import {
  BookOpen,
  Disc3,
  GitCompareArrows,
  Heart,
  Home,
  Info,
  Library,
  Mic,
  Moon,
  Music2,
  Sun,
  Users,
} from "lucide-vue-next";
import { brandMark, brandName, brandTagline, getRelease, releases, site } from "../data";
import { hrefFor, route, type Route } from "../lib/route";
import { library } from "../store/library";

const mainLinks = [
  { name: "home" as const, label: "Home", icon: Home, to: hrefFor({ name: "home" }) },
  { name: "releases" as const, label: "Releases", icon: Disc3, to: hrefFor({ name: "releases" }) },
  { name: "library" as const, label: "Thư viện", icon: Library, to: hrefFor({ name: "library" }) },
  { name: "about" as const, label: "About", icon: Info, to: hrefFor({ name: "about" }) },
];

const currentRelease = computed(() => {
  const current = route.value;
  if ("releaseId" in current) return getRelease(current.releaseId) ?? releases[0];
  return releases[0];
});

const releaseLinks = computed(() => {
  const release = currentRelease.value;
  if (!release) return [];
  return [
    { name: "release" as const, label: "Release", icon: Music2, to: hrefFor({ name: "release", releaseId: release.id }), routeName: "release" },
    { name: "compare" as const, label: "So sánh bản mix", icon: GitCompareArrows, to: hrefFor({ name: "compare", releaseId: release.id }), routeName: "compare" },
    { name: "lyrics" as const, label: "Lời bài hát", icon: Mic, to: hrefFor({ name: "lyrics", releaseId: release.id }), routeName: "lyrics" },
    { name: "credits" as const, label: "Credits", icon: Users, to: hrefFor({ name: "credits", releaseId: release.id }), routeName: "credits" },
    { name: "notes" as const, label: "Production notes", icon: BookOpen, to: hrefFor({ name: "notes", releaseId: release.id }), routeName: "notes" },
  ];
});

function isMainActive(name: Route["name"]): boolean {
  return route.value.name === name;
}

function isReleaseActive(routeName: string): boolean {
  const current = route.value;
  return current.name === routeName && "releaseId" in current && current.releaseId === currentRelease.value?.id;
}
</script>

<template>
  <aside class="fixed inset-y-0 left-0 z-30 hidden w-[248px] flex-col border-r border-line/70 bg-surface/55 px-4 pb-[118px] pt-7 backdrop-blur-xl md:flex">
    <a href="#/" class="flex items-center gap-3 px-2" :aria-label="`${brandName} — ${brandTagline}`">
      <span class="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-text font-display text-[15px] font-bold tracking-[-0.04em] text-canvas">{{ brandMark }}</span>
      <span class="min-w-0">
        <span class="block truncate font-display text-[16px] font-semibold leading-tight tracking-[-0.02em]">{{ brandName }}</span>
        <span class="block truncate font-mono text-[9px] uppercase tracking-[0.24em] text-muted">{{ brandTagline }}</span>
      </span>
    </a>

    <nav class="mt-9 flex-1 overflow-y-auto no-scrollbar" aria-label="Điều hướng chính">
      <div class="px-3 font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Listen</div>
      <div class="mt-2 space-y-0.5">
        <a
          v-for="item in mainLinks"
          :key="item.name"
          :href="item.to"
          class="group flex h-10 items-center gap-3 rounded-lg px-3 text-[13.5px] font-medium transition-colors duration-150"
          :class="isMainActive(item.name) ? 'bg-text/[0.07] text-text' : 'text-muted hover:bg-text/[0.04] hover:text-text'"
          :aria-current="isMainActive(item.name) ? 'page' : undefined"
        >
          <component :is="item.icon" :size="17" :stroke-width="1.8" :class="isMainActive(item.name) ? 'text-accent' : ''" />
          {{ item.label }}
          <span v-if="isMainActive(item.name)" class="ml-auto h-1.5 w-1.5 rounded-full bg-accent" />
        </a>
      </div>

      <template v-if="currentRelease">
        <div class="mt-8 flex items-center justify-between px-3">
          <span class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Đang xem</span>
          <span class="max-w-[120px] truncate font-mono text-[10px] text-muted">{{ currentRelease.title }}</span>
        </div>
        <div class="mt-2 space-y-0.5">
          <a
            v-for="item in releaseLinks"
            :key="item.name"
            :href="item.to"
            class="group flex h-9 items-center gap-3 rounded-lg pl-8 pr-3 text-[13px] transition-colors duration-150"
            :class="isReleaseActive(item.routeName) ? 'text-accent' : 'text-muted hover:bg-text/[0.04] hover:text-text'"
            :aria-current="isReleaseActive(item.routeName) ? 'page' : undefined"
          >
            <component :is="item.icon" :size="15" :stroke-width="1.8" />
            {{ item.label }}
          </a>
        </div>
      </template>

      <div v-if="library.favorites.length" class="mt-8 px-3">
        <a href="#/library" class="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em] text-faint hover:text-muted">
          <Heart :size="12" :class="library.favorites.length ? 'fill-accent text-accent' : ''" />
          {{ library.favorites.length }} đã yêu thích
        </a>
      </div>
    </nav>

    <div class="mt-4 border-t border-line/70 px-2 pt-4">
      <button
        type="button"
        class="flex h-10 w-full items-center justify-between rounded-lg px-2 text-[12.5px] text-muted transition-colors hover:bg-text/[0.04] hover:text-text"
        :aria-label="library.theme === 'dark' ? 'Chuyển sang giao diện sáng' : 'Chuyển sang giao diện tối'"
        @click="library.toggleTheme()"
      >
        <span class="flex items-center gap-2.5">
          <component :is="library.theme === 'dark' ? Sun : Moon" :size="16" />
          {{ library.theme === "dark" ? "Light mode" : "Dark mode" }}
        </span>
        <span class="font-mono text-[9px] uppercase tracking-[0.16em] text-faint">Theme</span>
      </button>
      <p class="mt-2 px-2 font-mono text-[9px] leading-relaxed text-faint/70">
        {{ site.footer || "Static release platform · v0.1" }}
      </p>
    </div>
  </aside>
</template>
