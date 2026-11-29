// Review sheet for the 3D renders: current image (left) vs new render (right) for every matched item.
// Usage: node scripts/craft-data/contact-sheet.mjs <models.json> <renders dir> <AH_img dir> <out.png>
import fs from "fs";
import path from "path";
import sharp from "sharp";

const [matchFile, renderDir, ahDir, outPng] = process.argv.slice(2);
const { matches } = JSON.parse(fs.readFileSync(matchFile, "utf-8"));
const CELL = 128;
const COLS = 4;
const LABEL = 22;
const entries = Object.entries(matches);
const rows = Math.ceil(entries.length / COLS);
const width = COLS * (CELL * 2 + 24);
const height = rows * (CELL + LABEL + 12);

const layers = [];
for (const [i, [name, m]] of entries.entries()) {
  const x = (i % COLS) * (CELL * 2 + 24);
  const y = Math.floor(i / COLS) * (CELL + LABEL + 12);
  const current = path.join(ahDir, m.current_img);
  if (fs.existsSync(current)) {
    layers.push({ input: await sharp(current).resize(CELL, CELL, { fit: "contain", kernel: "nearest", background: { r: 0, g: 0, b: 0, alpha: 0 } }).png().toBuffer(), left: x, top: y });
  }
  const render = path.join(renderDir, m.img);
  if (fs.existsSync(render)) {
    layers.push({ input: await sharp(render).resize(CELL, CELL).png().toBuffer(), left: x + CELL + 8, top: y });
  }
  const svg = `<svg width="${CELL * 2 + 8}" height="${LABEL}"><text x="0" y="16" font-family="sans-serif" font-size="13" fill="#e6e6e6">${name}</text></svg>`;
  layers.push({ input: Buffer.from(svg), left: x, top: y + CELL + 2 });
}
await sharp({ create: { width, height, channels: 4, background: { r: 30, g: 34, b: 44, alpha: 1 } } }).composite(layers).png().toFile(outPng);
console.log("sheet:", outPng, entries.length, "items");
