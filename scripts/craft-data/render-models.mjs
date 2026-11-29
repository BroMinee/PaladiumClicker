// Render GeckoLib / Bedrock geometry models (Lindworm) to transparent isometric WebP images.
// three.js runs in headless Chromium (Playwright); both come from the project's node_modules.
// Geometry conventions follow Blockbench's Bedrock import: x mirrored, rotations in ZYX order (degrees),
// per-face uv ({ uv, uv_size }) or box uv ([u, v] + mirror), inflate, nested bones with pivots.
// Usage: node scripts/craft-data/render-models.mjs <models.json from match_models.py> <out dir> [size]
import fs from "fs";
import http from "http";
import path from "path";
import { createRequire } from "module";
import sharp from "sharp";
import { chromium } from "playwright";

const [matchFile, outDir, sizeArg] = process.argv.slice(2);
const OUTPUT_SIZE = Number(sizeArg || 128);
const RENDER_SIZE = OUTPUT_SIZE * 2;
const require = createRequire(import.meta.url);
const threeBuild = path.dirname(require.resolve("three"));

const server = http.createServer((req, res) => {
  if (req.url === "/") {
    res.setHeader("Content-Type", "text/html");
    res.end("<!doctype html><html><body></body></html>");
    return;
  }
  const file = path.join(threeBuild, path.basename(req.url));
  if (!fs.existsSync(file)) {
    res.statusCode = 404;
    res.end();
    return;
  }
  res.setHeader("Content-Type", "text/javascript");
  fs.createReadStream(file).pipe(res);
});

async function renderInPage({ model, texture, size }) {
  const threeUrl = "/three.module.js"; // served from node_modules/three/build
  const THREE = await import(threeUrl);
  const geo = model["minecraft:geometry"][0];
  const tw = geo.description.texture_width;
  const th = geo.description.texture_height;

  // texture, first frame only for animated strips (frames stacked vertically)
  const img = await new Promise((resolve, reject) => {
    const i = new Image();
    i.onload = () => resolve(i);
    i.onerror = reject;
    i.src = texture;
  });
  const frameHeight = Math.round(img.width * th / tw);
  const frame = document.createElement("canvas");
  frame.width = img.width;
  frame.height = Math.min(img.height, frameHeight);
  frame.getContext("2d").drawImage(img, 0, 0);
  const tex = new THREE.CanvasTexture(frame);
  tex.magFilter = THREE.NearestFilter;
  tex.minFilter = THREE.NearestFilter;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.flipY = false;
  const material = new THREE.MeshBasicMaterial({ map: tex, transparent: true, alphaTest: 0.1, vertexColors: true, side: THREE.DoubleSide });

  // Minecraft-like directional shading per face
  const shade = { up: 1.0, down: 0.5, north: 0.8, south: 0.8, east: 0.6, west: 0.6 };
  const rad = THREE.MathUtils.degToRad;

  function faceRects(cube) {
    const [w, h, d] = cube.size.map((s) => Math.abs(s));
    if (Array.isArray(cube.uv)) {
      const [u, v] = cube.uv;
      const r = {
        up: [u + d, v, w, d], down: [u + d + w, v + d, w, -d],
        east: [u, v + d, d, h], north: [u + d, v + d, w, h],
        west: [u + d + w, v + d, d, h], south: [u + d + w + d, v + d, w, h],
      };
      if (cube.mirror) {
        for (const k of Object.keys(r)) {
          r[k] = [r[k][0] + r[k][2], r[k][1], -r[k][2], r[k][3]];
        }
        [r.east, r.west] = [r.west, r.east];
      }
      return r;
    }
    const r = {};
    for (const [k, f] of Object.entries(cube.uv || {})) {
      r[k] = [f.uv[0], f.uv[1], f.uv_size[0], f.uv_size[1]];
    }
    return r;
  }

  function cubeMesh(cube) {
    const inf = cube.inflate || 0;
    const xs = [-(cube.origin[0] + cube.size[0]), -cube.origin[0]];
    const ys = [cube.origin[1], cube.origin[1] + cube.size[1]];
    const zs = [cube.origin[2], cube.origin[2] + cube.size[2]];
    const x0 = Math.min(...xs) - inf;
    const x1 = Math.max(...xs) + inf;
    const y0 = Math.min(...ys) - inf;
    const y1 = Math.max(...ys) + inf;
    const z0 = Math.min(...zs) - inf;
    const z1 = Math.max(...zs) + inf;
    // corners seen from outside: top-left, top-right, bottom-left, bottom-right
    const faces = {
      north: [[x1, y1, z0], [x0, y1, z0], [x1, y0, z0], [x0, y0, z0]],
      south: [[x0, y1, z1], [x1, y1, z1], [x0, y0, z1], [x1, y0, z1]],
      east: [[x1, y1, z1], [x1, y1, z0], [x1, y0, z1], [x1, y0, z0]],
      west: [[x0, y1, z0], [x0, y1, z1], [x0, y0, z0], [x0, y0, z1]],
      up: [[x0, y1, z0], [x1, y1, z0], [x0, y1, z1], [x1, y1, z1]],
      down: [[x0, y0, z1], [x1, y0, z1], [x0, y0, z0], [x1, y0, z0]],
    };
    const rects = faceRects(cube);
    const pos = [];
    const uv = [];
    const col = [];
    const idx = [];
    for (const [name, corners] of Object.entries(faces)) {
      const rect = rects[name];
      if (!rect) {
        continue;
      }
      const [u, v, w, h] = rect;
      const uvs = [[u, v], [u + w, v], [u, v + h], [u + w, v + h]];
      const base = pos.length / 3;
      for (let i = 0; i < 4; i++) {
        pos.push(...corners[i]);
        uv.push(uvs[i][0] / tw, uvs[i][1] / th);
        col.push(shade[name], shade[name], shade[name]);
      }
      idx.push(base, base + 2, base + 1, base + 1, base + 2, base + 3);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
    g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    g.setIndex(idx);
    let mesh = new THREE.Mesh(g, material);
    if (cube.rotation) {
      const p = cube.pivot || [0, 0, 0];
      const pivot = new THREE.Group();
      pivot.position.set(-p[0], p[1], p[2]);
      pivot.rotation.set(rad(-cube.rotation[0]), rad(-cube.rotation[1]), rad(cube.rotation[2]), "ZYX");
      mesh.position.set(p[0], -p[1], -p[2]);
      pivot.add(mesh);
      mesh = pivot;
    }
    return mesh;
  }

  // bones: group placed at its pivot (relative to the parent pivot), rotated, cubes offset back
  const root = new THREE.Group();
  const groups = {};
  for (const bone of geo.bones || []) {
    const g = new THREE.Group();
    const p = bone.pivot || [0, 0, 0];
    g.userData.pivot = [-p[0], p[1], p[2]];
    if (bone.rotation) {
      g.rotation.set(rad(-bone.rotation[0]), rad(-bone.rotation[1]), rad(bone.rotation[2]), "ZYX");
    }
    const inner = new THREE.Group();
    inner.position.set(-g.userData.pivot[0], -g.userData.pivot[1], -g.userData.pivot[2]);
    g.add(inner);
    g.userData.inner = inner;
    for (const cube of bone.cubes || []) {
      inner.add(cubeMesh(cube));
    }
    groups[bone.name] = g;
  }
  for (const bone of geo.bones || []) {
    const g = groups[bone.name];
    g.position.set(...g.userData.pivot);
    const parent = bone.parent && groups[bone.parent];
    (parent ? parent.userData.inner : root).add(g);
  }

  // same view as the block renders: from north-west, ~30 degrees above, fitted to the bounds
  const scene = new THREE.Scene();
  scene.add(root);
  const box = new THREE.Box3().setFromObject(root);
  if (box.isEmpty()) {
    return null;
  }
  const center = box.getCenter(new THREE.Vector3());
  const radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 1);
  const cam = new THREE.OrthographicCamera(-radius, radius, radius, -radius, 0.1, radius * 10);
  cam.position.copy(center).addScaledVector(new THREE.Vector3(-1, 0.82, -1).normalize(), radius * 4);
  cam.lookAt(center);
  cam.updateMatrixWorld();
  const pts = [];
  for (const x of [box.min.x, box.max.x]) {
    for (const y of [box.min.y, box.max.y]) {
      for (const z of [box.min.z, box.max.z]) {
        pts.push(new THREE.Vector3(x, y, z).project(cam));
      }
    }
  }
  const px = pts.map((p) => p.x * radius);
  const py = pts.map((p) => p.y * radius);
  const half = Math.max(Math.max(...px) - Math.min(...px), Math.max(...py) - Math.min(...py)) / 2 * 1.04;
  const cx = (Math.max(...px) + Math.min(...px)) / 2;
  const cy = (Math.max(...py) + Math.min(...py)) / 2;
  Object.assign(cam, { left: cx - half, right: cx + half, top: cy + half, bottom: cy - half });
  cam.updateProjectionMatrix();

  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, preserveDrawingBuffer: true });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setClearColor(0x000000, 0);
  renderer.render(scene, cam);
  const url = canvas.toDataURL("image/png");
  renderer.dispose();
  return url;
}

await new Promise((resolve) => server.listen(0, resolve));
const port = server.address().port;
const { matches } = JSON.parse(fs.readFileSync(matchFile, "utf-8"));
fs.mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
const page = await browser.newPage();
await page.goto(`http://localhost:${port}/`);
const done = [];
const failed = [];
for (const [name, m] of Object.entries(matches)) {
  try {
    const model = JSON.parse(fs.readFileSync(m.model, "utf-8").replace(/^﻿/, ""));
    const texture = "data:image/png;base64," + fs.readFileSync(m.texture).toString("base64");
    const url = await page.evaluate(renderInPage, { model, texture, size: RENDER_SIZE });
    if (!url) {
      failed.push(`${name}: empty model`);
      continue;
    }
    const png = Buffer.from(url.split(",")[1], "base64");
    await sharp(png).resize(OUTPUT_SIZE, OUTPUT_SIZE, { kernel: "lanczos3" }).webp({ lossless: true }).toFile(path.join(outDir, m.img));
    done.push(name);
  } catch (error) {
    failed.push(`${name}: ${error.message}`);
  }
}
await browser.close();
server.close();
console.log(JSON.stringify({ rendered: done.length, failed }, null, 1));
