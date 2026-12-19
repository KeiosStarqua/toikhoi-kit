<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  ArrowLeft,
  ArrowRightLeft,
  Headphones,
  Pause,
  Play,
  Repeat,
  RotateCcw,
} from "lucide-vue-next";
import Waveform from "../components/Waveform.vue";
import { getPlayable, versionKey } from "../data";
import { formatLoudness, formatTime } from "../lib/format";
import { hrefFor } from "../lib/route";
import { defaultPairForRelease, player, type CompareSide } from "../store/player";
import type { StudioRelease } from "../types";

const props = defineProps<{ release: StudioRelease }>();

const sides: CompareSide[] = ["A", "B"];
const playableVersions = computed(() => props.release.versions.filter((version) => Boolean(version.audio)));
const initialA = ref("");
const initialB = ref("");

function versionIdFromKey(key: string): string {
  return key.split("::")[1] ?? "";
}

function setupPair() {
  const [a, b] = defaultPairForRelease(props.release.id);
  initialA.value = versionIdFromKey(a) || props.release.versions[0]?.id || "";
  initialB.value = versionIdFromKey(b) || props.release.versions[props.release.versions.length - 1]?.id || "";
}

setupPair();

const aKey = computed(() => (initialA.value ? versionKey(props.release.id, initialA.value) : ""));
const bKey = computed(() => (initialB.value ? versionKey(props.release.id, initialB.value) : ""));
const aVersion = computed(() => props.release.versions.find((version) => version.id === initialA.value));
const bVersion = computed(() => props.release.versions.find((version) => version.id === initialB.value));
const activeSide = computed(() => player.compare.activeSide);
const activeKey = computed(() => (activeSide.value === "A" ? aKey.value : bKey.value));
const activePlayable = computed(() => getPlayable(activeKey.value));
const activeVersion = computed(() => activePlayable.value?.version ?? aVersion.value);
const progress = computed(() => (player.duration > 0 ? Math.min(1, player.currentTime / player.duration) : 0));

const selectedRegion = computed(() => props.release.regions.find((region) => region.id === player.compare.loopRegionId) ?? null);
const loopFractions = computed(() => {
  if (!player.compare.loopOn || !selectedRegion.value || player.duration <= 0) return { start: null, end: null };
  return {
    start: Math.min(1, selectedRegion.value.startSec / player.duration),
    end: Math.min(1, selectedRegion.value.endSec / player.duration),
  };
});

const changes = computed(() => {
  if (!bVersion.value) return [];
  if (bVersion.value.changelog?.length) return bVersion.value.changelog;
  return ["Phiên bản B là bản mix mới hơn; nghe A/B để so sánh trực tiếp."];
});

const loudnessDelta = computed(() => {
  const a = aVersion.value?.loudnessLufs;
  const b = bVersion.value?.loudnessLufs;
  if (a == null || b == null) return null;
  return b - a;
});

function onSelectVersion(side: CompareSide, event: Event) {
  const value = (event.target as HTMLSelectElement).value;
  selectVersion(side, value);
}

function onLoopRegionChange(event: Event) {
  player.setCompareLoopRegion((event.target as HTMLSelectElement).value || null);
}

function selectVersion(side: CompareSide, value: string) {
  if (side === "A") {
    if (value === initialB.value) return;
    initialA.value = value;
  } else {
    if (value === initialA.value) return;
    initialB.value = value;
  }
}

function seekRatio(ratio: number) {
  if (player.duration > 0) player.seek(ratio * player.duration);
}

function switchSide(side: CompareSide) {
  if (player.compare.activeSide === side) return;
  player.setCompareSide(side);
}

function versionFor(side: CompareSide) {
  return side === "A" ? aVersion.value : bVersion.value;
}

function panelName(version: typeof aVersion.value, side: CompareSide): string {
  if (!version) return "";
  return player.compare.blind ? `Version ${side}` : `${version.id} — ${version.title}`;
}

function versionSubtitle(side: CompareSide): string {
  return versionFor(side)?.subtitle ?? "";
}

function versionIdLabel(side: CompareSide): string {
  return versionFor(side)?.id ?? "—";
}

function versionLoudness(side: CompareSide): number | undefined {
  return versionFor(side)?.loudnessLufs;
}

onMounted(() => {
  if (!playableVersions.value.length) return;
  player.startCompare(aKey.value, bKey.value);
  if (player.compare.loopRegionId == null && props.release.regions.length) {
    player.setCompareLoopRegion(props.release.regions[0].id);
  }
});

watch([aKey, bKey], ([a, b]) => {
  if (a && b && initialA.value && initialB.value) player.startCompare(a, b);
});
</script>

<template>
  <div class="animate-fade-rise">
    <div class="mb-6 flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em] text-faint">
      <a :href="hrefFor({ name: 'release', releaseId: release.id })" class="inline-flex items-center gap-1.5 transition-colors hover:text-muted">
        <ArrowLeft :size="12" />
        {{ release.title }}
      </a>
      <span>/</span>
      <span class="text-muted">Compare versions</span>
    </div>

    <header class="flex flex-wrap items-end justify-between gap-5 border-b border-line/70 pb-7">
      <div>
        <div class="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.19em] text-accent">
          <span class="h-px w-9 bg-accent/60" />
          A/B listening
        </div>
        <h1 class="mt-3 font-display text-[clamp(40px,6vw,68px)] font-bold leading-[0.9] tracking-[-0.06em]">
          {{ release.title }} <span class="text-muted">· Compare</span>
        </h1>
        <p class="mt-2 max-w-xl text-[13.5px] leading-relaxed text-muted">
          Đưa hai phiên bản lên cùng một trục thời gian. Chuyển A/B để nghe ngay tại đúng vị trí đang phát, bật level-match và lặp lại một đoạn để nghe kỹ hơn.
        </p>
      </div>
      <button
        type="button"
        class="inline-flex h-10 items-center gap-2 rounded-full border px-4 text-[12px] transition-colors"
        :class="player.compare.blind ? 'border-accent bg-accent/10 text-accent' : 'border-line text-muted hover:text-text'"
        :aria-pressed="player.compare.blind"
        @click="player.setCompareBlind(!player.compare.blind)"
      >
        <Headphones :size="14" />
        {{ player.compare.blind ? "Blind mode: Bật" : "Blind comparison" }}
      </button>
    </header>

    <div v-if="!playableVersions.length" class="mt-8 rounded-2xl border border-dashed border-line/80 px-6 py-10 text-center text-[14px] text-muted">
      Release này chưa có phiên bản nào có audio để so sánh.
    </div>

    <template v-else>
    <!-- Version A/B panels -->
    <section class="mt-7 grid grid-cols-1 gap-4 lg:grid-cols-2">
      <div
        v-for="side in sides"
        :key="side"
        class="rounded-2xl border p-5 transition-all duration-200 md:p-6"
        :class="activeSide === side ? 'border-accent/70 bg-accent/[0.07]' : 'border-line/80 bg-surface/40 hover:border-line-strong'"
      >
        <div
          role="button"
          tabindex="0"
          class="w-full text-left"
          :aria-label="`Nghe phiên bản ${side}`"
          @click="switchSide(side)"
          @keydown.enter="switchSide(side)"
          @keydown.space.prevent="switchSide(side)"
        >
          <div class="flex items-center justify-between">
            <span class="font-mono text-[11px] font-semibold uppercase tracking-[0.16em]" :class="activeSide === side ? 'text-accent' : 'text-faint'">
              {{ side }}
            </span>
            <span v-if="activeSide === side" class="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.13em] text-accent">
              <span class="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
              Đang nghe
            </span>
            <span v-else class="font-mono text-[10px] uppercase tracking-[0.12em] text-faint">Nhấn để chuyển</span>
          </div>
          <div class="mt-3 font-display text-[26px] font-semibold leading-tight tracking-[-0.035em] md:text-[32px]">
            {{ panelName(versionFor(side), side) }}
          </div>
          <div v-if="!player.compare.blind && versionSubtitle(side)" class="mt-1 text-[13px] text-muted">
            {{ versionSubtitle(side) }}
          </div>
        </div>

        <div class="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line/60 pt-3">
          <div class="flex items-center gap-3 font-mono text-[10.5px] text-faint">
            <span>{{ versionIdLabel(side) }}</span>
            <span>{{ formatLoudness(versionLoudness(side)) }}</span>
          </div>
          <label class="relative inline-flex items-center">
            <span class="sr-only">Chọn phiên bản {{ side }}</span>
            <select
              class="h-9 appearance-none rounded-full border border-line bg-surface/80 pl-3 pr-8 text-[12px] text-text outline-none transition-colors hover:border-accent/50 focus-visible:border-accent"
              :value="side === 'A' ? initialA : initialB"
              @click.stop
              @change="onSelectVersion(side, $event)"
            >
              <option
                v-for="version in playableVersions"
                :key="version.id"
                :value="version.id"
                :disabled="version.id === (side === 'A' ? initialB : initialA)"
              >
                {{ version.id }} — {{ version.title }}
              </option>
            </select>
            <span class="pointer-events-none absolute right-3 text-[9px] text-faint">▾</span>
          </label>
        </div>
      </div>
    </section>

    <!-- Transport -->
    <section class="mt-7 rounded-2xl border border-line/70 bg-surface/35 p-5 md:p-6">
      <div class="flex flex-col gap-5 lg:flex-row lg:items-center">
        <div class="flex items-center gap-4">
          <button
            type="button"
            class="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-accent text-on-accent transition-all hover:brightness-105 active:scale-95"
            :aria-label="player.playing ? 'Tạm dừng' : 'Phát'"
            @click="player.togglePlay()"
          >
            <Pause v-if="player.playing" :size="21" fill="currentColor" />
            <Play v-else :size="21" fill="currentColor" class="ml-0.5" />
          </button>
          <div>
            <div class="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Vị trí phát</div>
            <div class="mt-0.5 font-display text-[26px] font-semibold tabular tracking-[-0.03em]">
              {{ formatTime(player.currentTime) }}
              <span class="text-[15px] font-normal text-muted">/ {{ formatTime(player.duration) }}</span>
            </div>
          </div>
        </div>

        <div class="flex-1 lg:px-4">
          <Waveform
            :peaks="activeVersion?.peaks"
            :seed="activeKey"
            :progress="progress"
            :height="68"
            :loop-start="loopFractions.start"
            :loop-end="loopFractions.end"
            :label="`Tiến trình ${activeVersion?.title ?? ''}`"
            @seek="seekRatio"
          />
          <div class="mt-2 flex items-center justify-between font-mono text-[10px] text-faint">
            <span>{{ activePlayable?.version.id }} · {{ activePlayable?.version.title }}</span>
            <span>Chuyển A/B giữ nguyên vị trí phát</span>
          </div>
        </div>

        <div class="flex shrink-0 items-center gap-2">
          <div class="flex rounded-full border border-line bg-surface/80 p-1">
            <button
              v-for="side in sides"
              :key="side"
              type="button"
              class="inline-flex h-9 items-center gap-1.5 rounded-full px-4 font-mono text-[11px] font-semibold uppercase tracking-[0.1em] transition-colors"
              :class="activeSide === side ? 'bg-accent text-on-accent' : 'text-muted hover:text-text'"
              :aria-pressed="activeSide === side"
              @click="switchSide(side)"
            >
              <ArrowRightLeft v-if="activeSide === side" :size="12" />
              {{ side }}
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- Controls + changelog -->
    <section class="mt-8 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
      <div>
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">A/B tools</div>
        <div class="mt-4 divide-y divide-line/70 border-y border-line/70">
          <div class="flex items-center justify-between gap-4 py-4">
            <div>
              <div class="text-[14px] font-medium">Level-matched comparison</div>
              <div class="mt-0.5 text-[12px] text-muted">Bù loudness giữa A và B để không bị đánh lừa bởi độ to.</div>
            </div>
            <button
              type="button"
              role="switch"
              :aria-checked="player.compare.levelMatch"
              class="relative h-6 w-11 shrink-0 rounded-full transition-colors"
              :class="player.compare.levelMatch ? 'bg-accent' : 'bg-elevated'"
              @click="player.setCompareLevelMatch(!player.compare.levelMatch)"
            >
              <span class="absolute top-0.5 h-5 w-5 rounded-full transition-transform" :class="player.compare.levelMatch ? 'left-[22px] bg-on-accent' : 'left-0.5 bg-muted'" />
            </button>
          </div>

          <div class="flex items-center justify-between gap-4 py-4">
            <div>
              <div class="text-[14px] font-medium">Loop region</div>
              <div class="mt-0.5 text-[12px] text-muted">Lặp một đoạn để nghe chi tiết từng lớp mix.</div>
            </div>
            <button
              type="button"
              role="switch"
              :aria-checked="player.compare.loopOn"
              :disabled="!selectedRegion"
              class="relative h-6 w-11 shrink-0 rounded-full transition-colors disabled:opacity-40"
              :class="player.compare.loopOn ? 'bg-accent' : 'bg-elevated'"
              @click="player.setCompareLoopOn(!player.compare.loopOn)"
            >
              <span class="absolute top-0.5 h-5 w-5 rounded-full transition-transform" :class="player.compare.loopOn ? 'left-[22px] bg-on-accent' : 'left-0.5 bg-muted'" />
            </button>
          </div>

          <div class="py-4">
            <div class="flex items-center justify-between">
              <label for="loop-region" class="text-[14px] font-medium">Vùng lặp</label>
              <Repeat :size="15" class="text-muted" />
            </div>
            <select
              id="loop-region"
              class="mt-3 h-10 w-full rounded-lg border border-line bg-surface/70 px-3 text-[13px] text-text outline-none focus-visible:border-accent"
              :value="player.compare.loopRegionId ?? ''"
              @change="onLoopRegionChange"
            >
              <option value="">Không chọn vùng</option>
              <option v-for="region in release.regions" :key="region.id" :value="region.id">
                {{ region.label }} · {{ formatTime(region.startSec) }} – {{ formatTime(region.endSec) }}
              </option>
            </select>
            <p class="mt-2 font-mono text-[10px] text-faint">Alignment theo thời gian thực của bản A/B; bật loop để lặp đúng đoạn đã chọn.</p>
          </div>
        </div>
      </div>

      <div>
        <div class="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Changelog</div>
        <h2 class="mt-3 font-display text-[24px] font-semibold tracking-[-0.035em] md:text-[28px]">
          {{ player.compare.blind ? "Những gì thay đổi" : `Từ ${aVersion?.id} đến ${bVersion?.id}` }}
        </h2>
        <ul class="mt-5 divide-y divide-line/70 border-y border-line/70">
          <li v-for="change in changes" :key="change" class="flex gap-3 py-3.5 text-[13.5px] leading-relaxed text-muted">
            <span class="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
            <span>{{ change }}</span>
          </li>
        </ul>
        <div class="mt-5 grid grid-cols-2 gap-4">
          <div class="rounded-xl border border-line/70 p-4">
            <div class="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">{{ panelName(aVersion, "A") }}</div>
            <div class="mt-2 font-display text-[20px] font-semibold">{{ aVersion?.loudnessLufs != null ? `${aVersion.loudnessLufs.toFixed(1)} LUFS` : "—" }}</div>
            <div class="mt-1 text-[12px] text-muted">{{ aVersion?.subtitle ?? "—" }}</div>
          </div>
          <div class="rounded-xl border border-line/70 p-4">
            <div class="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">{{ panelName(bVersion, "B") }}</div>
            <div class="mt-2 font-display text-[20px] font-semibold">{{ bVersion?.loudnessLufs != null ? `${bVersion.loudnessLufs.toFixed(1)} LUFS` : "—" }}</div>
            <div class="mt-1 text-[12px] text-muted">
              <template v-if="loudnessDelta != null">
                {{ loudnessDelta >= 0 ? "+" : "" }}{{ loudnessDelta.toFixed(1) }} dB so với A
              </template>
              <template v-else>—</template>
            </div>
          </div>
        </div>
        <p class="mt-4 flex items-center gap-2 font-mono text-[10px] text-faint">
          <RotateCcw :size="12" />
          A/B chỉ đổi nguồn phát, không đặt lại playhead.
        </p>
      </div>
    </section>
    </template>
  </div>
</template>
