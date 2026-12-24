/**
 * Draw the pictures that other programs show: the icons, and the picture of a shared link.
 *
 *   make pictures
 */

import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { launch } from "./visit.ts";

const APP = join(import.meta.dirname, "../app");
const icon = readFileSync(join(APP, "icon.svg"), "utf8");
const font = (path: string) =>
  readFileSync(join(import.meta.dirname, "../node_modules", path), "base64");
const serif = font(
  "@fontsource/hedvig-letters-serif/files/hedvig-letters-serif-latin-400-normal.woff2",
);
const sans = font("@fontsource-variable/host-grotesk/files/host-grotesk-latin-wght-normal.woff2");

const mark = `<svg viewBox="1 1 20 23"><path d="M1 1h20v23l-3.3-2-3.4 2-3.3-2-3.3 2-3.4-2L1 24z"/></svg>`;
const LINK = `
  <style>
    @font-face { font-family: Hedvig; src: url(data:font/woff2;base64,${serif}) }
    @font-face { font-family: Host; src: url(data:font/woff2;base64,${sans}); font-weight: 300 800 }
    body { margin: 0; padding: 14px; height: 630px; box-sizing: border-box; background: #ece3d0;
      font-family: Host; color: #161615 }
    .name { display: flex; align-items: center; gap: 14px; height: 82px; padding-left: 34px;
      font-size: 36px; font-weight: 500; letter-spacing: -.03em }
    .name svg { width: 32px; height: 36px }
    .stage { height: 520px; border-radius: 44px; background: #161615; color: #ece3d0;
      display: flex; flex-direction: column; align-items: center; justify-content: center;
      text-align: center }
    h1 { margin: 0; font: 400 104px/1.02 Hedvig; letter-spacing: -.035em }
    p { margin: 26px 0 38px; font-size: 30px; color: #b8b09f }
    .answers { display: flex; gap: 14px; font: 400 40px/1 Hedvig }
    .answers b { font-weight: 400; padding: 16px 34px 18px; border-radius: 14px; background: #fff;
      color: #161615 }
    .answers b + b { background: none; box-shadow: inset 0 0 0 2px #ece3d0; color: #ece3d0 }
    .answers b + b + b { background: #ff6200; box-shadow: none; color: #fff }
  </style>
  <div class="name">${mark}Tillkeeper</div>
  <div class="stage">
    <h1>A check before<br>your AI agent pays</h1>
    <p>Each payment gets one of three answers, with reasons.</p>
    <div class="answers"><b>Allow</b><b>Hold</b><b>Block</b></div>
  </div>`;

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
writeFileSync(join(APP, "apple-icon.png"), await square(180, 0, "#ff6200"));
writeFileSync(join(APP, "favicon.ico"), ico(await square(48, 0, "transparent"), 48));
await browser.close();
