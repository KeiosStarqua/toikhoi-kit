function hexToRgb(hex: string): [number, number, number] | null {
  const value = hex.trim().replace(/^#/, "");
  const full = value.length === 3 ? value.split("").map((c) => c + c).join("") : value;
  if (!/^[0-9a-f]{6}$/i.test(full)) return null;
  return [
    parseInt(full.slice(0, 2), 16),
    parseInt(full.slice(2, 4), 16),
    parseInt(full.slice(4, 6), 16),
  ];
}

function rgbToHsl(r: number, g: number, b: number): [number, number, number] {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h = 0;
  if (max === rn) h = (gn - bn) / d + (gn < bn ? 6 : 0);
  else if (max === gn) h = (bn - rn) / d + 2;
  else h = (rn - gn) / d + 4;
  return [h * 60, s, l];
}

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}

export function applyArtworkAccent(hex: string | null | undefined): void {
  const rgb = hex ? hexToRgb(hex) : null;
  const [hue, sat] = rgb ? rgbToHsl(...rgb) : [162, 0.26];
  const dark = `hsl(${Math.round(hue)} ${Math.round(clamp01(sat) * 34 + 14)}% 80%)`;
  const light = `hsl(${Math.round(hue)} ${Math.round(clamp01(sat) * 30 + 20)}% 30%)`;
  const root = document.documentElement;
  root.style.setProperty("--art-accent-dark", dark);
  root.style.setProperty("--art-accent-light", light);
}

export async function extractAccent(src: string | undefined): Promise<string | null> {
  if (!src) return null;
  try {
    const image = new Image();
    if (/^https?:\/\//i.test(src)) image.crossOrigin = "anonymous";
    image.src = src;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = 48;
    canvas.height = 48;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return null;
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    const buckets = new Map<number, { weight: number; r: number; g: number; b: number }>();
    for (let i = 0; i < data.length; i += 4) {
      const a = data[i + 3];
      if (a < 128) continue;
      const r = data[i];
      const g = data[i + 1];
      const b = data[i + 2];
      const max = Math.max(r, g, b);
      const min = Math.min(r, g, b);
      const brightness = (max + min) / 510;
      const saturation = max === 0 ? 0 : (max - min) / max;
      if (brightness < 0.18 || brightness > 0.94) continue;
      const weight = 0.15 + saturation * 1.2;
      const key = ((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4);
      const bucket = buckets.get(key) ?? { weight: 0, r: 0, g: 0, b: 0 };
      bucket.weight += weight;
      bucket.r += r * weight;
      bucket.g += g * weight;
      bucket.b += b * weight;
      buckets.set(key, bucket);
    }
    let best: { weight: number; r: number; g: number; b: number } | null = null;
    for (const bucket of buckets.values()) {
      if (!best || bucket.weight > best.weight) best = bucket;
    }
    if (!best || best.weight <= 0) return null;
    const toHex = (value: number) => Math.round(value / best!.weight).toString(16).padStart(2, "0");
    return `#${toHex(best.r)}${toHex(best.g)}${toHex(best.b)}`;
  } catch {
    return null;
  }
}
