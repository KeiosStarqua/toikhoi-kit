<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { fallbackPeaks } from "../lib/peaks";
import { library } from "../store/library";

const props = withDefaults(
  defineProps<{
    seed: string;
    peaks?: number[];
    progress?: number;
    height?: number;
    interactive?: boolean;
    label?: string;
    loopStart?: number | null;
    loopEnd?: number | null;
    buffered?: number;
  }>(),
  {
    progress: 0,
    height: 44,
    interactive: true,
    label: "Tiến trình âm thanh",
    loopStart: null,
    loopEnd: null,
    buffered: 0,
  },
);

const emit = defineEmits<{ (event: "seek", ratio: number): void }>();

const canvas = ref<HTMLCanvasElement | null>(null);
let observer: ResizeObserver | null = null;
let dragging = false;

const normalizedPeaks = computed(() => props.peaks && props.peaks.length ? props.peaks : fallbackPeaks(props.seed, 120));
const progressRatio = computed(() => Math.min(1, Math.max(0, props.progress)));

function resample(source: number[], count: number): number[] {
  if (source.length === count) return source;
  const result: number[] = [];
  for (let i = 0; i < count; i += 1) {
    const start = Math.floor((i / count) * source.length);
    const end = Math.max(start + 1, Math.floor(((i + 1) / count) * source.length));
    let max = 0;
    for (let j = start; j < end && j < source.length; j += 1) max = Math.max(max, source[j]);
    result.push(max);
  }
  return result;
}

function draw() {
  const el = canvas.value;
  if (!el) return;
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const dpr = window.devicePixelRatio || 1;
  el.width = Math.floor(rect.width * dpr);
  el.height = Math.floor(rect.height * dpr);
  const ctx = el.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);

  const styles = getComputedStyle(document.documentElement);
  const accent = styles.getPropertyValue("--accent").trim() || "#D5E9E0";
  const text = styles.getPropertyValue("--text").trim() || "#F5F5F5";
  const width = rect.width;
  const height = rect.height;
  const count = Math.max(28, Math.min(180, Math.floor(width / 3.4)));
  const bars = resample(normalizedPeaks.value, count);
  const gap = Math.max(1.2, width / count * 0.34);
  const barWidth = Math.max(1, (width - gap * (count - 1)) / count);
  const middle = height / 2;
  const maxHalf = height * 0.44;

  if (props.loopStart != null && props.loopEnd != null && props.loopEnd > props.loopStart) {
    ctx.fillStyle = accent;
    ctx.globalAlpha = 0.08;
    ctx.fillRect(props.loopStart * width, 0, (props.loopEnd - props.loopStart) * width, height);
    ctx.globalAlpha = 0.55;
    ctx.fillRect(props.loopStart * width, 0, 1, height);
    ctx.fillRect(props.loopEnd * width - 1, 0, 1, height);
    ctx.globalAlpha = 1;
  }

  for (let i = 0; i < count; i += 1) {
    const x = i * (barWidth + gap);
    const value = Math.max(0.08, Math.min(1, bars[i]));
    const half = Math.max(1.2, value * maxHalf);
    const played = (i + 0.5) / count <= progressRatio.value;
    ctx.fillStyle = played ? accent : text;
    ctx.globalAlpha = played ? 1 : 0.2;
    const radius = Math.min(barWidth / 2, 2.5);
    const y = middle - half;
    ctx.beginPath();
    ctx.roundRect(x, y, barWidth, half * 2, radius);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
}

function ratioFromEvent(event: PointerEvent): number {
  const el = canvas.value;
  if (!el) return 0;
  const rect = el.getBoundingClientRect();
  return Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
}

function onPointerDown(event: PointerEvent) {
  if (!props.interactive) return;
  dragging = true;
  canvas.value?.setPointerCapture(event.pointerId);
  emit("seek", ratioFromEvent(event));
  draw();
}

function onPointerMove(event: PointerEvent) {
  if (!dragging || !props.interactive) return;
  emit("seek", ratioFromEvent(event));
}

function onPointerUp(event: PointerEvent) {
  if (!dragging) return;
  dragging = false;
  if (canvas.value?.hasPointerCapture(event.pointerId)) canvas.value.releasePointerCapture(event.pointerId);
}

function onKeydown(event: KeyboardEvent) {
  if (!props.interactive) return;
  let delta = 0;
  if (event.key === "ArrowRight" || event.key === "ArrowUp") delta = 0.03;
  if (event.key === "ArrowLeft" || event.key === "ArrowDown") delta = -0.03;
  if (event.key === "PageUp") delta = 0.1;
  if (event.key === "PageDown") delta = -0.1;
  if (event.key === "Home") {
    event.preventDefault();
    emit("seek", 0);
    return;
  }
  if (event.key === "End") {
    event.preventDefault();
    emit("seek", 1);
    return;
  }
  if (delta !== 0) {
    event.preventDefault();
    emit("seek", Math.min(1, Math.max(0, progressRatio.value + delta)));
  }
}

onMounted(() => {
  draw();
  if (canvas.value) {
    observer = new ResizeObserver(() => draw());
    observer.observe(canvas.value);
  }
});

onBeforeUnmount(() => observer?.disconnect());

watch(
  () => [props.progress, props.peaks, props.seed, props.loopStart, props.loopEnd, props.height, library.theme],
  () => draw(),
  { deep: true },
);
</script>

<template>
  <canvas
    ref="canvas"
    :style="{ height: `${height}px` }"
    class="block w-full select-none rounded-sm"
    :class="interactive ? 'cursor-pointer touch-none' : ''"
    role="slider"
    :tabindex="interactive ? 0 : -1"
    :aria-label="label"
    aria-valuemin="0"
    aria-valuemax="100"
    :aria-valuenow="Math.round(progressRatio * 100)"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointercancel="onPointerUp"
    @keydown="onKeydown"
  />
</template>
