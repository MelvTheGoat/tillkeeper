/**
 * Draw the pictures that other programs show: the icons, and the picture of a shared link.
 *
 *   make pictures
 */

import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { launch } from "./visit.ts";

const APP = join(import.meta.dirname, "../app");
const FONTS = join(import.meta.dirname, "../node_modules/@fontsource-variable/ibm-plex-sans");
const icon = readFileSync(join(APP, "icon.svg"), "utf8");
const font = readFileSync(join(FONTS, "files/ibm-plex-sans-latin-wght-normal.woff2"), "base64");

const LINK = `
  <style>
    @font-face { font-family: Plex; src: url(data:font/woff2;base64,${font}); font-weight: 100 700 }
    body { margin: 0; padding: 0 96px; height: 630px; box-sizing: border-box; display: flex;
      flex-direction: column; justify-content: center; background: #1e1e1c; color: #d8cbb3;
      font-family: Plex }
    .name { display: flex; align-items: center; gap: 20px; font-size: 40px; font-weight: 600 }
    .name svg { width: 60px; height: 60px }
    h1 { margin: 44px 0 28px; font-size: 84px; line-height: 1.08; font-weight: 600; color: #fff }
    p { margin: 0; font-size: 36px; line-height: 1.4 }
  </style>
  <div class="name">${icon}Tillkeeper</div>
  <h1>A check before your<br>AI agent pays</h1>
  <p>Allow, hold or block, with reasons. Before the money moves.</p>`;

const browser = await launch();

async function draw(html: string, width: number, height: number): Promise<Buffer> {
  const page = await browser.newPage({ viewport: { width, height } });
  await page.setContent(html);
  await page.evaluate(() => document.fonts.ready);
  const picture = await page.screenshot({ omitBackground: true });
  await page.close();
  return picture;
}

const square = (size: number, space: number, background: string) =>
  draw(
    `<style>body { margin: 0; background: ${background} }
      svg { display: block; box-sizing: border-box; padding: ${space}px; width: ${size}px; height: ${size}px }
    </style>${icon}`,
    size,
    size,
  );

/** Old programs ask for favicon.ico. The format is a short list in front of a PNG picture. */
function ico(picture: Buffer, size: number): Buffer {
  const list = Buffer.alloc(22);
  list.writeUInt16LE(1, 2); // It holds icons,
  list.writeUInt16LE(1, 4); // one of them.
  list.writeUInt8(size, 6);
  list.writeUInt8(size, 7);
  list.writeUInt16LE(1, 10);
  list.writeUInt16LE(32, 12); // Bits for each dot.
  list.writeUInt32LE(picture.length, 14);
  list.writeUInt32LE(list.length, 18);
  return Buffer.concat([list, picture]);
}

writeFileSync(join(APP, "../public/link.png"), await draw(LINK, 1200, 630));
writeFileSync(join(APP, "apple-icon.png"), await square(180, 24, "#1e1e1c"));
writeFileSync(join(APP, "favicon.ico"), ico(await square(48, 0, "transparent"), 48));
await browser.close();
