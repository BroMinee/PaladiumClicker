// Convert staged textures to lossless WebP.
// - block textures that are 16x16 and fully opaque get the isometric render of misc-scripts/rendererIsometric.js
//   (same transforms, sizes, _top/_side/_front lookup and exclusion list), re-implemented with sharp only (no
//   node-canvas): each output pixel is supersampled 4x4, mapped back through the face transforms and sampled
//   bilinearly, like canvas drawImage with smoothing enabled;
// - everything else is converted as a flat image (first frame only for animated strips).
// Usage: node scripts/craft-data/convert-images.mjs <staging dir> <out webp dir>
import fs from "fs";
import path from "path";
import sharp from "sharp";

const [inDir, outDir] = process.argv.slice(2);
const SIZE = 16;
const SCALE = 3;
const SUB = 4;

// textures that must stay flat (list from misc-scripts/rendererIsometric.js), compared lower-case
const INVALID = new Set(["alarm_off", "alarm_on", "axe", "axe_pattern", "bed_head_top", "bed_feet_top", "birch_trapdoor",
  "carpentry_bench", "comparator_off", "comparator_on", "corrupted_bed_head_top", "corrupted_bed_feet_top",
  "corsair_banner", "creeper_splush", "deer_0", "deer_1", "deer_2", "deer_3", "deer_4", "deer_5", "fastsword_pattern",
  "flower_totem", "hammer_pattern", "passifwither_head", "pickaxe", "petrock", "pickaxe_pattern", "repeater_off",
  "repeater_on", "shovel", "shovel_pattern", "sleigh", "spikeamethyst_1", "spikeamethyst_2", "spikediamond_1",
  "spikediamond_2", "spikegold_1", "spikegold_2", "spikeiron_1", "spikeiron_2", "spikepaladium_1", "spikepaladium_2",
  "spiketitane_1", "spiketitane_2", "spikewood_1", "spikewood_2", "sword", "sword_pattern", "totem",
  "berry_xp_bush_ripe_fast"]);

/**
 * Load a texture as raw RGBA, or null when it is not a 16x16 fully opaque square.
 * @param {string} file
 * @returns {Promise<Buffer | null>}
 */
async function loadOpaqueSquare(file) {
  const meta = await sharp(file).metadata();
  let image = sharp(file);
  if (meta.width === SIZE && meta.height > SIZE && meta.height % SIZE === 0) {
    // animated texture (vertical strip of frames): first frame
    image = image.extract({ left: 0, top: 0, width: SIZE, height: SIZE });
  }
  const { data, info } = await image.ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  if (info.width !== SIZE || info.height !== SIZE) {
    return null;
  }
  for (let i = 3; i < data.length; i += 4) {
    if (data[i] < 255) {
      return null;
    }
  }
  return data;
}

/**
 * Bilinear sample (clamp to edge) at texture coordinates (u, v) in pixels.
 * @param {Buffer} tex
 * @param {number} u
 * @param {number} v
 * @returns {number[]}
 */
function sample(tex, u, v) {
  const x = Math.min(Math.max(u - 0.5, 0), SIZE - 1);
  const y = Math.min(Math.max(v - 0.5, 0), SIZE - 1);
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const x1 = Math.min(x0 + 1, SIZE - 1);
  const y1 = Math.min(y0 + 1, SIZE - 1);
  const fx = x - x0;
  const fy = y - y0;
  const out = [0, 0, 0, 0];
  for (let c = 0; c < 4; c++) {
    const p00 = tex[(y0 * SIZE + x0) * 4 + c];
    const p10 = tex[(y0 * SIZE + x1) * 4 + c];
    const p01 = tex[(y1 * SIZE + x0) * 4 + c];
    const p11 = tex[(y1 * SIZE + x1) * 4 + c];
    out[c] = (p00 * (1 - fx) + p10 * fx) * (1 - fy) + (p01 * (1 - fx) + p11 * fx) * fy;
  }
  return out;
}

/**
 * Isometric render with the transforms of rendererIsometric.js (applyIsometricTransform).
 * @param {{top: Buffer, side: Buffer, front: Buffer}} faces
 * @returns {{data: Buffer, width: number, height: number}}
 */
function renderIsometric(faces) {
  const isoWidth = 0.5;
  const skew = isoWidth * 2;
  const z = SCALE * SIZE / 2;
  const sideHeight = SIZE * 1.2;
  const width = SIZE * 2 * SCALE;
  const height = Math.floor(SIZE * SCALE + sideHeight * SCALE);
  // [texture, a, b, c, d, e, f, dx, dy, dw, dh] in drawing order: top, right (side), left (front)
  const draws = [
    [faces.top, 1, -isoWidth, 1, isoWidth, 0, 0, -z - 1, z, SIZE * SCALE, SIZE * SCALE + 1.5],
    [faces.side, 1, -isoWidth, 0, skew, 0, isoWidth, SIZE * SCALE, SIZE * SCALE + z, SIZE * SCALE, sideHeight * SCALE],
    [faces.front, 1, isoWidth, 0, skew, 0, 0, 0, z, SIZE * SCALE, sideHeight * SCALE],
  ];
  const out = Buffer.alloc(width * height * 4);
  const n = SUB * SUB;
  for (let py = 0; py < height; py++) {
    for (let px = 0; px < width; px++) {
      let accR = 0;
      let accG = 0;
      let accB = 0;
      let accA = 0;
      for (let sy = 0; sy < SUB; sy++) {
        for (let sx = 0; sx < SUB; sx++) {
          const X = px + (sx + 0.5) / SUB;
          const Y = py + (sy + 0.5) / SUB;
          let r = 0;
          let g = 0;
          let b = 0;
          let a = 0;
          for (const [tex, ma, mb, mc, md, me, mf, dx, dy, dw, dh] of draws) {
            const det = ma * md - mb * mc;
            const x = (md * (X - me) - mc * (Y - mf)) / det;
            const y = (-mb * (X - me) + ma * (Y - mf)) / det;
            const u = (x - dx) / dw * SIZE;
            const v = (y - dy) / dh * SIZE;
            if (u < 0 || v < 0 || u >= SIZE || v >= SIZE) {
              continue;
            }
            const [sr, sg, sb, sa] = sample(tex, u, v);
            const alpha = sa / 255;
            // source-over, premultiplied
            r = sr * alpha + r * (1 - alpha);
            g = sg * alpha + g * (1 - alpha);
            b = sb * alpha + b * (1 - alpha);
            a = alpha + a * (1 - alpha);
          }
          accR += r;
          accG += g;
          accB += b;
          accA += a;
        }
      }
      const alpha = accA / n;
      if (alpha > 0) {
        const o = (py * width + px) * 4;
        out[o] = Math.round(accR / n / alpha);
        out[o + 1] = Math.round(accG / n / alpha);
        out[o + 2] = Math.round(accB / n / alpha);
        out[o + 3] = Math.round(alpha * 255);
      }
    }
  }
  return { data: out, width, height };
}

fs.mkdirSync(outDir, { recursive: true });
const manifest = JSON.parse(fs.readFileSync(path.join(inDir, "manifest.json"), "utf-8"));
let flat = 0;
let iso = 0;
const failed = [];
for (const entry of manifest) {
  const src = path.join(inDir, entry.main);
  const dest = path.join(outDir, entry.dest);
  try {
    const textureName = path.basename(entry.texture || entry.main, ".png").toLowerCase();
    let rendered = false;
    if (entry.kind === "block" && !INVALID.has(textureName)) {
      const main = await loadOpaqueSquare(src);
      const faces = {};
      for (const face of ["top", "side", "front"]) {
        if (entry.faces[face]) {
          const tex = await loadOpaqueSquare(path.join(inDir, entry.faces[face]));
          if (tex) {
            faces[face] = tex;
          }
        }
      }
      if (main || Object.keys(faces).length > 0) {
        // same fallbacks as applyIsometricTransform, plus the main texture itself (e.g. log_oak + log_oak_top)
        const top = faces.top ?? main ?? faces.side ?? faces.front;
        const side = faces.side ?? main ?? faces.front ?? top;
        const front = faces.front ?? side;
        const { data, width, height } = renderIsometric({ top, side, front });
        await sharp(data, { raw: { width, height, channels: 4 } }).webp({ lossless: true }).toFile(dest);
        iso++;
        rendered = true;
      }
    }
    if (!rendered) {
      const meta = await sharp(src).metadata();
      let image = sharp(src);
      if (meta.height > meta.width) {
        // animated texture (vertical strip of frames): keep the first square frame
        image = image.extract({ left: 0, top: 0, width: meta.width, height: meta.width });
      }
      await image.webp({ lossless: true }).toFile(dest);
      flat++;
    }
  } catch (error) {
    failed.push(`${entry.dest}: ${error.message}`);
  }
}
console.log(JSON.stringify({ isometric: iso, flat, failed }, null, 1));
