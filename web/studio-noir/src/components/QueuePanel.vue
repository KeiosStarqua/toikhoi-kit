<script setup lang="ts">
import { computed } from "vue";
import { ListMusic, Pause, Play, Trash2, X } from "lucide-vue-next";
import { getPlayable } from "../data";
import { player } from "../store/player";

const queue = computed(() =>
  player.queue
    .map((key) => getPlayable(key))
    .filter((item): item is NonNullable<typeof item> => Boolean(item)),
);

function close() {
  player.setQueueOpen(false);
}
</script>

<template>
  <Transition
    enter-active-class="transition-transform duration-250 ease-out"
    enter-from-class="translate-x-full"
    leave-active-class="transition-transform duration-200 ease-in"
    leave-to-class="translate-x-full"
  >
    <aside
      v-if="player.queueOpen"
      class="fixed inset-y-0 right-0 z-[55] flex w-full max-w-[380px] flex-col border-l border-line/70 bg-surface shadow-2xl"
      aria-label="Hàng đợi phát nhạc"
    >
      <div class="flex h-16 items-center justify-between border-b border-line/70 px-5">
        <div class="flex items-center gap-2.5">
          <ListMusic :size="17" class="text-accent" />
          <h2 class="font-display text-[15px] font-semibold">Hàng đợi</h2>
          <span class="font-mono text-[10px] text-faint">{{ queue.length }}</span>
        </div>
        <button type="button" class="grid h-10 w-10 place-items-center rounded-full text-muted hover:text-text" aria-label="Đóng hàng đợi" @click="close">
          <X :size="18" />
        </button>
      </div>
      <div class="flex-1 overflow-y-auto p-3 pb-[110px]">
        <div v-if="!queue.length" class="px-4 py-10 text-center text-[13px] text-muted">Hàng đợi trống.</div>
        <div
          v-for="item in queue"
          :key="item.key"
          class="group flex items-center gap-3 rounded-xl px-3 py-2.5 transition-colors"
          :class="item.key === player.currentKey ? 'bg-accent/[0.08]' : 'hover:bg-text/[0.04]'"
        >
          <span class="w-5 shrink-0 text-center font-mono text-[10px] text-faint">
            <component :is="item.key === player.currentKey && player.playing ? Pause : Play" :size="12" :class="item.key === player.currentKey ? 'text-accent' : ''" />
          </span>
          <button type="button" class="min-w-0 flex-1 text-left" @click="player.playKey(item.key)">
            <div class="truncate text-[13.5px] font-medium" :class="item.key === player.currentKey ? 'text-accent' : 'text-text'">
              {{ item.version.id }} — {{ item.version.title }}
            </div>
            <div class="mt-0.5 truncate text-[11.5px] text-muted">{{ item.release.title }} · {{ item.release.artist }}</div>
          </button>
          <button
            type="button"
            class="grid h-9 w-9 shrink-0 place-items-center rounded-full text-faint opacity-0 transition-opacity hover:text-danger group-hover:opacity-100 focus:opacity-100 max-md:opacity-100"
            :aria-label="`Xoá ${item.version.title} khỏi hàng đợi`"
            @click="player.removeFromQueue(item.key)"
          >
            <Trash2 :size="14" />
          </button>
        </div>
      </div>
    </aside>
  </Transition>
</template>
