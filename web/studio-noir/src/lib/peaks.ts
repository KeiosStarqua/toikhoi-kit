export function fallbackPeaks(seed: string, count = 96): number[] {
  let hash = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  let state = hash >>> 0;
  const next = () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 0xffffffff;
  };
  const values: number[] = [];
  for (let i = 0; i < count; i += 1) {
    const phase = i / count;
    const envelope = 0.55 + 0.45 * Math.sin(Math.PI * phase);
    const pulse = 0.55 + 0.45 * Math.sin(phase * Math.PI * 6);
    values.push(Math.min(1, Math.max(0.08, (0.35 + next() * 0.65) * envelope * (0.7 + pulse * 0.3))));
  }
  return values;
}
