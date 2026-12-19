export function formatTime(seconds: number | undefined | null): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "0:00";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatTimeMs(ms: number | undefined | null): string {
  if (ms == null || !Number.isFinite(ms)) return "0:00";
  return formatTime(ms / 1000);
}

export function clamp(value: number, min = 0, max = 1): number {
  return Math.min(max, Math.max(min, value));
}

export function cn(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

export function formatLoudness(lufs: number | undefined | null): string {
  if (lufs == null || !Number.isFinite(lufs)) return "—";
  return `${lufs.toFixed(1)} LUFS`;
}

export function padNumber(n: number, width = 2): string {
  return String(n).padStart(width, "0");
}

export function versionNumberLabel(versionId: string, index: number): string {
  const match = /^v(\d+)$/i.exec(versionId);
  return match ? `v${match[1]}` : `v${index + 1}`;
}
