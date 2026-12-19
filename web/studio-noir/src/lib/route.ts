import { ref } from "vue";

export type Route =
  | { name: "home" }
  | { name: "releases" }
  | { name: "release"; releaseId: string }
  | { name: "compare"; releaseId: string }
  | { name: "lyrics"; releaseId: string }
  | { name: "credits"; releaseId: string }
  | { name: "notes"; releaseId: string }
  | { name: "library" }
  | { name: "about" };

function clean(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

export function parseHash(hash: string): Route {
  const path = hash.replace(/^#/, "") || "/";
  const parts = path.split("/").filter(Boolean).map(clean);
  if (parts.length === 0) return { name: "home" };
  const [first, second, third] = parts;
  if (first === "releases") return { name: "releases" };
  if (first === "library") return { name: "library" };
  if (first === "about") return { name: "about" };
  if (first === "release" && second) {
    if (third === "compare") return { name: "compare", releaseId: second };
    if (third === "lyrics") return { name: "lyrics", releaseId: second };
    if (third === "credits") return { name: "credits", releaseId: second };
    if (third === "notes") return { name: "notes", releaseId: second };
    return { name: "release", releaseId: second };
  }
  return { name: "home" };
}

export function routePath(route: Route): string {
  switch (route.name) {
    case "home":
      return "/";
    case "releases":
      return "/releases";
    case "library":
      return "/library";
    case "about":
      return "/about";
    case "release":
      return `/release/${route.releaseId}`;
    case "compare":
      return `/release/${route.releaseId}/compare`;
    case "lyrics":
      return `/release/${route.releaseId}/lyrics`;
    case "credits":
      return `/release/${route.releaseId}/credits`;
    case "notes":
      return `/release/${route.releaseId}/notes`;
  }
}

export function hrefFor(route: Route): string {
  return `#${routePath(route)}`;
}

export function navigate(route: Route): void {
  const target = hrefFor(route);
  if (window.location.hash !== target) {
    window.location.hash = target;
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
}

export const route = ref<Route>(parseHash(window.location.hash));

window.addEventListener("hashchange", () => {
  route.value = parseHash(window.location.hash);
});
