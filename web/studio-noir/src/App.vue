<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from "vue";
import MobileHeader from "./components/MobileHeader.vue";
import NowPlaying from "./components/NowPlaying.vue";
import PlayerBar from "./components/PlayerBar.vue";
import QueuePanel from "./components/QueuePanel.vue";
import Sidebar from "./components/Sidebar.vue";
import { brandName, getFeaturedVersion, getRelease, releases, site, versionKey } from "./data";
import { route } from "./lib/route";
import { applyArtworkAccent, extractAccent } from "./lib/theme";
import { library } from "./store/library";
import { player } from "./store/player";
import HomePage from "./pages/HomePage.vue";
import ReleasesPage from "./pages/ReleasesPage.vue";
import ReleaseDetailPage from "./pages/ReleaseDetailPage.vue";
import ComparePage from "./pages/ComparePage.vue";
import LyricsPage from "./pages/LyricsPage.vue";
import CreditsPage from "./pages/CreditsPage.vue";
import NotesPage from "./pages/NotesPage.vue";
import LibraryPage from "./pages/LibraryPage.vue";
import AboutPage from "./pages/AboutPage.vue";

const currentRelease = computed(() => {
  const current = route.value;
  if ("releaseId" in current) return getRelease(current.releaseId);
  return releases[0];
});

const notFound = computed(() => {
  const current = route.value;
  return "releaseId" in current && !getRelease(current.releaseId);
});

const accentRelease = computed(
  () =>
    currentRelease.value?.versions.length
      ? currentRelease.value
      : releases.find((item) => item.versions.length > 0) ?? releases[0],
);

let accentToken = 0;

function syncTheme() {
  const root = document.documentElement;
  root.dataset.theme = library.theme;
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) meta.content = library.theme === "dark" ? "#101012" : "#F3F0EA";
}

function syncTitle() {
  const current = route.value;
  const release = currentRelease.value;
  let label = brandName;
  if (current.name === "home") label = release ? release.title : brandName;
  else if (current.name === "releases") label = "Releases";
  else if (current.name === "library") label = "Thư viện";
  else if (current.name === "about") label = "About";
  else if (current.name === "compare") label = release ? `Compare · ${release.title}` : "Compare";
  else if (current.name === "lyrics") label = release ? `Lyrics · ${release.title}` : "Lyrics";
  else if (current.name === "credits") label = release ? `Credits · ${release.title}` : "Credits";
  else if (current.name === "notes") label = release ? `Production notes · ${release.title}` : "Production notes";
  else if (current.name === "release") label = release ? release.title : "Release";
  document.title = `${label} — ${brandName}`;
}

watch(
  () => library.theme,
  () => syncTheme(),
  { immediate: true },
);

watch(
  () => accentRelease.value?.id,
  async () => {
    const release = accentRelease.value;
    const token = ++accentToken;
    applyArtworkAccent(release?.accent ?? site.accent ?? "#739F8E");
    if (release?.artwork) {
      const extracted = await extractAccent(release.artwork);
      if (token === accentToken && extracted) applyArtworkAccent(extracted);
    }
  },
  { immediate: true },
);

watch(
  [() => route.value, () => currentRelease.value?.title],
  () => syncTitle(),
  { immediate: true, deep: true },
);

watch(
  () => route.value,
  (next, previous) => {
    if (previous?.name === "compare" && next.name !== "compare") {
      player.stopCompare();
    }
  },
);

function onKeydown(event: KeyboardEvent) {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
  const target = event.target as HTMLElement | null;
  if (target?.closest("input, textarea, select, button, a, [contenteditable='true']")) return;
  if (event.code === "Space") {
    event.preventDefault();
    player.togglePlay();
    return;
  }
  if (event.key === "Escape") {
    if (player.nowPlayingOpen) player.closeNowPlaying();
    else if (player.queueOpen) player.setQueueOpen(false);
  }
}

onMounted(() => {
  if (!player.currentKey) {
    for (const release of releases) {
      const featured = getFeaturedVersion(release);
      if (featured?.audio) {
        player.prepareKey(versionKey(release.id, featured.id));
        break;
      }
    }
  }
  window.addEventListener("keydown", onKeydown);
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <div class="min-h-screen page-bg text-text">
    <Sidebar />
    <MobileHeader />

    <main class="min-h-screen md:pl-[248px]">
      <div class="mx-auto w-full max-w-[1380px] px-5 pb-[176px] pt-5 md:px-10 md:pb-[148px] md:pt-10">
        <div v-if="notFound" class="mx-auto max-w-lg py-24 text-center">
          <div class="font-mono text-[10px] uppercase tracking-[0.2em] text-accent">404</div>
          <h1 class="mt-4 font-display text-[52px] font-bold leading-[0.9] tracking-[-0.06em]">Không tìm thấy release</h1>
          <p class="mt-4 text-[14px] text-muted">Đường dẫn này không tồn tại hoặc bản phát hành đã được di chuyển.</p>
          <a href="#/" class="mt-6 inline-flex h-11 items-center rounded-full bg-accent px-5 font-display text-[13px] font-semibold text-on-accent">
            Về trang chủ
          </a>
        </div>
        <template v-else>
          <HomePage v-if="route.name === 'home'" />
          <ReleasesPage v-else-if="route.name === 'releases'" />
          <ReleaseDetailPage v-else-if="route.name === 'release' && currentRelease" :release="currentRelease" />
          <ComparePage v-else-if="route.name === 'compare' && currentRelease" :release="currentRelease" />
          <LyricsPage v-else-if="route.name === 'lyrics' && currentRelease" :release="currentRelease" />
          <CreditsPage v-else-if="route.name === 'credits' && currentRelease" :release="currentRelease" />
          <NotesPage v-else-if="route.name === 'notes' && currentRelease" :release="currentRelease" />
          <LibraryPage v-else-if="route.name === 'library'" />
          <AboutPage v-else-if="route.name === 'about'" />
          <HomePage v-else />
        </template>
      </div>
    </main>

    <PlayerBar />
    <NowPlaying />
    <QueuePanel />
  </div>
</template>
