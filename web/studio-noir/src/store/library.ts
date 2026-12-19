import { reactive, watch } from "vue";
import type { Theme } from "../types";

interface LibraryState {
  favorites: string[];
  recent: string[];
  theme: Theme;
  toggleFavorite: (releaseId: string) => void;
  pushRecent: (versionKey: string) => void;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
}

const STORAGE_KEY = "studio-noir-library";

function loadSaved(): Partial<Pick<LibraryState, "favorites" | "recent" | "theme">> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Partial<Pick<LibraryState, "favorites" | "recent" | "theme">>;
    return {
      favorites: Array.isArray(parsed.favorites) ? parsed.favorites.filter((item) => typeof item === "string") : undefined,
      recent: Array.isArray(parsed.recent) ? parsed.recent.filter((item) => typeof item === "string") : undefined,
      theme: parsed.theme === "light" || parsed.theme === "dark" ? parsed.theme : undefined,
    };
  } catch {
    return {};
  }
}

const saved = loadSaved();

export const library = reactive<LibraryState>({
  favorites: saved.favorites ?? [],
  recent: saved.recent ?? [],
  theme: saved.theme ?? "dark",
  toggleFavorite: (releaseId: string) => {
    library.favorites = library.favorites.includes(releaseId)
      ? library.favorites.filter((id) => id !== releaseId)
      : [releaseId, ...library.favorites];
  },
  pushRecent: (versionKey: string) => {
    library.recent = [versionKey, ...library.recent.filter((item) => item !== versionKey)].slice(0, 24);
  },
  setTheme: (theme: Theme) => {
    library.theme = theme;
  },
  toggleTheme: () => {
    library.theme = library.theme === "dark" ? "light" : "dark";
  },
});

watch(
  () => [library.favorites, library.recent, library.theme],
  () => {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          favorites: library.favorites,
          recent: library.recent,
          theme: library.theme,
        }),
      );
    } catch {
      // Storage can be unavailable in private mode; the app still works.
    }
  },
  { deep: true },
);
