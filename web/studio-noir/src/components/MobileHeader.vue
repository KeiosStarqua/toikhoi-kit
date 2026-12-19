<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  BookOpen,
  Disc3,
  GitCompareArrows,
  Home,
  Info,
  Library,
  Menu,
  Mic,
  Moon,
  Music2,
  Sun,
  Users,
  X,
} from "lucide-vue-next";
import { brandMark, brandName, brandTagline, getRelease, releases } from "../data";
import { hrefFor, route, type Route } from "../lib/route";
import { library } from "../store/library";

const open = ref(false);

const currentRelease = computed(() => {
  const current = route.value;
  if ("releaseId" in current) return getRelease(current.releaseId) ?? releases[0];
  return releases[0];
});

const mainLinks = [
  { label: "Home", href: "#/", name: "home" as const, icon: Home },
  { label: "Releases", href: "#/releases", name: "releases" as const, icon: Disc3 },
  { label: "Thư viện", href: "#/library", name: "library" as const, icon: Library },
  { label: "About", href: "#/about", name: "about" as const, icon: Info },
];

const releaseLinks = computed(() => {
  const release = currentRelease.value;
  if (!release) return [];
  return [
    { label: "Release", icon: Music2, to: hrefFor({ name: "release", releaseId: release.id }), routeName: "release" as const },
    { label: "So sánh bản mix", icon: GitCompareArrows, to: hrefFor({ name: "compare", releaseId: release.id }), routeName: "compare" as const },
    { label: "Lời bài hát", icon: Mic, to: hrefFor({ name: "lyrics", releaseId: release.id }), routeName: "lyrics" as const },
    { label: "Credits", icon: Users, to: hrefFor({ name: "credits", releaseId: release.id }), routeName: "credits" as const },
    { label: "Production notes", icon: BookOpen, to: hrefFor({ name: "notes", releaseId: release.id }), routeName: "notes" as const },
  ];
});

function isMainActive(name: Route["name"]): boolean {
  return route.value.name === name;
}

function isReleaseActive(routeName: Route["name"]): boolean {
  const current = route.value;
  return current.name === routeName && "releaseId" in current && current.releaseId === currentRelease.value?.id;
}

watch(route, () => {
  open.value = false;
});
</script>

<template>
  <header class="sticky top-0 z-40 flex h-14 items-center justify-between border-b border-line/60 px-5 glass-bar md:hidden">
    <a href="#/" class="flex items-center gap-2.5" :aria-label="`${brandName} — ${brandTagline}`">
      <span class="grid h-8 w-8 place-items-center rounded-full bg-text font-display text-[13px] font-bold text-canvas">{{ brandMark }}</span>
      <span class="font-display text-[15px] font-semibold tracking-[-0.02em]">{{ brandName }}</span>
    </a>
    <div class="flex items-center gap-1.5">
      <button
        type="button"
        class="grid h-10 w-10 place-items-center rounded-full text-muted transition-colors hover:text-text"
        :aria-label="library.theme === 'dark' ? 'Chuyển giao diện sáng' : 'Chuyển giao diện tối'"
        @click="library.toggleTheme()"
      >
        <component :is="library.theme === 'dark' ? Sun : Moon" :size="18" />
      </button>
      <button
        type="button"
        class="grid h-10 w-10 place-items-center rounded-full text-text"
        aria-label="Mở menu"
        :aria-expanded="open"
        @click="open = true"
      >
        <Menu :size="21" />
      </button>
    </div>
  </header>

  <Transition
    enter-active-class="transition-opacity duration-200"
    enter-from-class="opacity-0"
    leave-active-class="transition-opacity duration-150"
    leave-to-class="opacity-0"
  >
    <div v-if="open" class="fixed inset-0 z-[60] flex flex-col bg-canvas/97 backdrop-blur-xl md:hidden">
      <div class="flex h-14 items-center justify-between border-b border-line/60 px-5">
        <span class="font-mono text-[10px] uppercase tracking-[0.2em] text-muted">{{ brandName }} · {{ brandTagline }}</span>
        <button type="button" class="grid h-10 w-10 place-items-center rounded-full text-text" aria-label="Đóng menu" @click="open = false">
          <X :size="20" />
        </button>
      </div>
      <nav class="flex-1 overflow-y-auto px-5 py-6" aria-label="Điều hướng mobile">
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Listen</div>
        <div class="mt-3 space-y-1">
          <a
            v-for="item in mainLinks"
            :key="item.name"
            :href="item.href"
            class="flex h-12 items-center gap-3 rounded-xl px-3 text-[16px] font-medium"
            :class="isMainActive(item.name) ? 'bg-text/[0.07] text-text' : 'text-muted'"
          >
            <component :is="item.icon" :size="19" />
            {{ item.label }}
          </a>
        </div>
        <template v-if="currentRelease">
          <div class="mt-8 font-mono text-[10px] uppercase tracking-[0.18em] text-faint">{{ currentRelease.title }}</div>
          <div class="mt-3 space-y-1">
            <a
              v-for="item in releaseLinks"
              :key="item.label"
              :href="item.to"
              class="flex h-11 items-center gap-3 rounded-xl px-3 text-[15px]"
              :class="isReleaseActive(item.routeName) ? 'text-accent' : 'text-muted'"
            >
              <component :is="item.icon" :size="18" />
              {{ item.label }}
            </a>
          </div>
        </template>
      </nav>
    </div>
  </Transition>
</template>
