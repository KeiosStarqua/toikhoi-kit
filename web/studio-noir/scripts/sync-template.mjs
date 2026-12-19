import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const src = resolve(root, "dist/index.html");
const dest = resolve(root, "../../src/toikhoi_kit/web/studio_template.html");

if (!existsSync(src)) {
  console.error(`Missing build output: ${src}`);
  process.exit(1);
}
mkdirSync(dirname(dest), { recursive: true });
copyFileSync(src, dest);
console.log(`Synced ${dest}`);
