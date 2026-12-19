<script setup lang="ts">
import { computed, nextTick, ref, watch, type ComponentPublicInstance } from "vue";
import { formatTimeMs } from "../lib/format";
import { player } from "../store/player";
import type { StudioRelease } from "../types";

const props = withDefaults(
  defineProps<{
    release: StudioRelease;
    compact?: boolean;
    showTimestamps?: boolean;
  }>(),
  { compact: false, showTimestamps: false },
);

const container = ref<HTMLElement | null>(null);
const lineRefs = ref<Array<HTMLElement | null>>([]);

const currentMs = computed(() => player.currentTime * 1000);

const activeIndex = computed(() => {
  const lines = props.release.lyrics;
  let active = -1;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (line.startMs == null) continue;
    const end = line.endMs ?? lines[i + 1]?.startMs ?? line.startMs + 6000;
    if (currentMs.value >= line.startMs && currentMs.value < end) return i;
    if (currentMs.value >= line.startMs) active = i;
  }
  return active;
});

const visibleLines = computed(() => {
  const lines = props.release.lyrics;
  if (!props.compact) return lines.map((line, index) => ({ line, index }));
  if (lines.length <= 6) return lines.map((line, index) => ({ line, index }));
  const center = activeIndex.value < 0 ? 2 : activeIndex.value;
  const start = Math.max(0, Math.min(lines.length - 5, center - 2));
  return lines.slice(start, start + 5).map((line, offset) => ({ line, index: start + offset }));
});

const activeVisiblePosition = computed(() => {
  const idx = visibleLines.value.findIndex((item) => item.index === activeIndex.value);
  return idx;
});

function lineTime(line: { startMs?: number }): string {
  return formatTimeMs(line.startMs);
}

function setLineRef(position: number, el: Element | ComponentPublicInstance | null) {
  lineRefs.value[position] = el instanceof HTMLElement ? el : null;
}

function seekToLine(line: { startMs?: number }) {
  if (line.startMs == null) return;
  player.seek(line.startMs / 1000);
}

watch(activeIndex, async () => {
  if (!props.compact) return;
  await nextTick();
  const pos = activeVisiblePosition.value;
  const node = lineRefs.value[pos];
  node?.scrollIntoView({ block: "center", behavior: "smooth" });
});

watch(
  () => props.release.id,
  () => {
    if (container.value) container.value.scrollTop = 0;
  },
);
</script>

<template>
  <div>
    <div v-if="!release.lyrics.length" class="py-10 text-sm text-muted">
      Bản phát hành này chưa có lời bài hát.
    </div>
    <div
      v-else
      ref="container"
      class="no-scrollbar overflow-y-auto"
      :class="compact ? 'max-h-[238px]' : 'max-h-none'"
    >
      <div :class="compact ? 'space-y-1 py-1' : 'space-y-1'">
        <button
          v-for="(item, position) in visibleLines"
          :key="item.line.id ?? item.index"
          :ref="(el) => setLineRef(position, el)"
          type="button"
          class="group flex w-full items-baseline gap-4 rounded-lg text-left transition-colors duration-200"
          :class="[
            compact ? 'px-2 py-2' : 'px-2 py-2.5 md:px-3',
            item.index === activeIndex ? 'bg-accent/[0.07]' : 'hover:bg-text/[0.035]',
          ]"
          @click="seekToLine(item.line)"
        >
          <span
            v-if="showTimestamps"
            class="w-12 shrink-0 font-mono text-[11px] tabular text-faint"
            :class="item.index === activeIndex ? 'text-accent' : ''"
          >
            {{ lineTime(item.line) }}
          </span>
          <span
            class="font-display leading-snug transition-colors duration-200"
            :class="[
              compact ? 'text-[17px] md:text-[19px]' : 'text-[19px] md:text-[24px]',
              item.index === activeIndex ? 'font-semibold text-text' : 'text-muted/65 group-hover:text-muted',
            ]"
          >
            {{ item.line.text }}
          </span>
        </button>
      </div>
    </div>
  </div>
</template>
