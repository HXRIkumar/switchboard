// Turns a page of this folder into a GIF in docs/images. From web/: node ../docs/demo/record.mjs gave-up (or: hero, assist)
// Needs ffmpeg and the browser of the web app's tests (npx playwright install chromium).
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(join(process.cwd(), "package.json"))("@playwright/test");
const here = fileURLToPath(new URL(".", import.meta.url));
const FPS = 12, HOLD = 3, name = process.argv[2] ?? "gave-up";
const frames = mkdtempSync(join(tmpdir(), "demo-"));
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1120, height: 690 } });
await page.goto(`file://${here}${name}.html`);
// The finished picture comes first, because some phones show only the first frame.
const held = HOLD * FPS, total = held + Math.round((await page.evaluate(() => window.length)) * FPS);
for (let i = 0; i < total; i++) {
  await page.evaluate((t) => window.show(t), i < held ? 99 : (i - held) / FPS);
  await page.screenshot({ path: join(frames, `${String(i).padStart(4, "0")}.png`) });
}
await browser.close();
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", join(frames, "%04d.png"),
  "-vf", "split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", join(here, `../images/${name}.gif`)]);
rmSync(frames, { recursive: true });
