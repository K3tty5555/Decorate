#!/usr/bin/env node
/**
 * DWG 户型图解析器 —— 装修 skill 配套工具
 *
 * 用法：
 *   node parse-dwg.mjs <input.dwg> [output_dir]
 *
 * 默认 output_dir = <input.dwg 所在目录>/<basename>-parsed/
 *
 * 输出：
 *   - dwg-data.json     完整结构化数据（房间面积/周长/坐标 + 文本 + 尺寸标注）
 *   - rooms.json        仅房间数据（最常用，用于直接喂给 agent）
 *   - floorplan.svg     渲染的户型图 SVG
 *   - floorplan.html    自包含 HTML（双击打开即可看）
 *   - summary.txt       人类可读摘要（房间面积一览表）
 *
 * 依赖：@mlightcad/libredwg-web（WebAssembly 版 LibreDWG，纯 JS 跑）
 * 由 run-parse-dwg.sh wrapper 自动 npm install
 */

import { Dwg_File_Type, LibreDwg } from '@mlightcad/libredwg-web';
import fs from 'fs';
import path from 'path';

// ---------- CLI ----------
const args = process.argv.slice(2);
if (args.length === 0 || args[0] === '-h' || args[0] === '--help') {
  console.error('Usage: node parse-dwg.mjs <input.dwg> [output_dir]');
  process.exit(1);
}
const inputPath = path.resolve(args[0]);
if (!fs.existsSync(inputPath)) {
  console.error(`ERROR: file not found: ${inputPath}`);
  process.exit(1);
}
const baseName = path.basename(inputPath, path.extname(inputPath));
const outputDir = args[1]
  ? path.resolve(args[1])
  : path.join(path.dirname(inputPath), `${baseName}-parsed`);
fs.mkdirSync(outputDir, { recursive: true });

console.log(`[parse-dwg] Input:  ${inputPath}`);
console.log(`[parse-dwg] Output: ${outputDir}`);

// ---------- Parse ----------
console.log('[parse-dwg] Loading LibreDWG WebAssembly...');
const wasmDir = path.join(
  path.dirname(new URL(import.meta.url).pathname),
  'node_modules/@mlightcad/libredwg-web/wasm/'
);
const libredwg = await LibreDwg.create(wasmDir);

console.log('[parse-dwg] Parsing DWG file...');
const fileContent = fs.readFileSync(inputPath);
const dwg = libredwg.dwg_read_data(new Uint8Array(fileContent), Dwg_File_Type.DWG);
if (!dwg) {
  console.error('[parse-dwg] ERROR: Failed to parse DWG');
  process.exit(2);
}
const db = libredwg.convert(dwg);
libredwg.dwg_free(dwg);

const entities = db.entities || [];
console.log(`[parse-dwg] Total entities: ${entities.length}`);

// ---------- Helpers ----------
function cleanText(t) {
  let s = (t.text || t.contents || '').toString();
  // 剥掉 MTEXT 格式控制码（\fXxx;、\C1;、\H2.5;、\P 段落符等）
  s = s.replace(/\\[A-Za-z][^;]*;/g, '');
  s = s.replace(/[\{\}]/g, '');
  s = s.replace(/\\P/g, ' ');
  return s.trim();
}

const ROOM_KEYWORDS = [
  '客厅', '客 厅',
  '餐厅', '餐 厅',
  '主卧', '主 卧',
  '次卧', '次 卧',
  '卧室',
  '厨房', '厨 房',
  '卫生间', '主卫', '次卫',
  '阳台', '生活阳台', '景观阳台',
  '过道', '走道',
  '玄关', '门厅',
  '书房',
  '储物间', '储物', '储藏室',
  '衣帽间',
  '入户花园'
];

function isRoomLabel(text) {
  const t = text.replace(/\s/g, '');
  if (!t) return false;
  // Skip "立面图" "墙砖" "地砖" 等组合词（文件里有大量这种装饰性标注）
  if (/立面图|大样图|节点图|详图|墙砖|地砖|示意图|图例/.test(text)) return false;
  return ROOM_KEYWORDS.some(k => t === k.replace(/\s/g, ''));
}

function isAreaLabel(text) {
  return /面积/.test(text) || /周长/.test(text);
}

// ---------- Extract texts ----------
const allTexts = [];
for (const e of entities) {
  if (e.type !== 'TEXT' && e.type !== 'MTEXT') continue;
  const x = e.insertionPoint?.x ?? e.startPoint?.x;
  const y = e.insertionPoint?.y ?? e.startPoint?.y;
  const text = cleanText(e);
  if (x == null || !text) continue;
  allTexts.push({ x, y, text, type: e.type, height: e.height || e.textHeight || null });
}

const roomLabels = allTexts.filter(t => isRoomLabel(t.text));
const areaLabels = allTexts.filter(t => isAreaLabel(t.text));

console.log(`[parse-dwg] Room labels found: ${roomLabels.length}`);
console.log(`[parse-dwg] Area labels found: ${areaLabels.length}`);

// ---------- Cluster: identify the floorplan area ----------
// DWG 文件可能包含多张图（平面图 + 立面图 + 详图）。
// 用 X 坐标分桶聚类，找出包含最多"房间标签"的簇 = 平面图。
function clusterByX(items, bucketSize = 25000) {
  const buckets = new Map();
  for (const it of items) {
    const k = Math.floor(it.x / bucketSize);
    if (!buckets.has(k)) buckets.set(k, []);
    buckets.get(k).push(it);
  }
  return buckets;
}

const buckets = clusterByX(roomLabels);
let bestBucket = null;
let bestCount = 0;
for (const [k, items] of buckets) {
  if (items.length > bestCount) {
    bestCount = items.length;
    bestBucket = items;
  }
}

if (!bestBucket || bestBucket.length === 0) {
  console.error('[parse-dwg] WARNING: no room labels found, output will be limited');
}

// 用最佳簇的范围作为平面图区域
let X_MIN, X_MAX, Y_MIN, Y_MAX;
if (bestBucket && bestBucket.length > 0) {
  const padding = 5000; // mm
  X_MIN = Math.min(...bestBucket.map(b => b.x)) - padding;
  X_MAX = Math.max(...bestBucket.map(b => b.x)) + padding;
  Y_MIN = Math.min(...bestBucket.map(b => b.y)) - padding;
  Y_MAX = Math.max(...bestBucket.map(b => b.y)) + padding;
  console.log(`[parse-dwg] Floorplan area: X[${X_MIN.toFixed(0)}-${X_MAX.toFixed(0)}] Y[${Y_MIN.toFixed(0)}-${Y_MAX.toFixed(0)}]`);
}

function inArea(x, y) {
  if (X_MIN == null) return true;
  return x >= X_MIN && x <= X_MAX && y >= Y_MIN && y <= Y_MAX;
}

// ---------- Build room data ----------
// 把每个房间标签和它最近的"面积/周长"标签关联起来
const rooms = [];
const roomsInArea = roomLabels.filter(r => inArea(r.x, r.y));
const areasInArea = areaLabels.filter(a => inArea(a.x, a.y));

for (const room of roomsInArea) {
  let nearestArea = null;
  let minDist = Infinity;
  for (const a of areasInArea) {
    const d = Math.hypot(a.x - room.x, a.y - room.y);
    if (d < minDist && d < 3000) { // 3 米内的"面积"标签认为是这个房间的
      minDist = d;
      nearestArea = a;
    }
  }
  // 解析 "面积：14.7平米    周长：15.5米" 格式
  let area = null, perimeter = null;
  if (nearestArea) {
    const am = nearestArea.text.match(/面积[：:]?\s*([\d.]+)/);
    const pm = nearestArea.text.match(/周长[：:]?\s*([\d.]+)/);
    if (am) area = parseFloat(am[1]);
    if (pm) perimeter = parseFloat(pm[1]);
  }
  // 推算尺寸（假设矩形）
  let estimatedDim = null;
  if (area && perimeter) {
    const halfP = perimeter / 2;
    const disc = halfP * halfP - 4 * area;
    if (disc >= 0) {
      const r = Math.sqrt(disc);
      estimatedDim = {
        a: ((halfP + r) / 2).toFixed(2),
        b: ((halfP - r) / 2).toFixed(2),
        shape: 'rectangular'
      };
    } else {
      estimatedDim = { shape: 'irregular', note: '非矩形（无法用面积+周长反推）' };
    }
  }
  rooms.push({
    name: room.text.replace(/\s/g, ''),
    nameRaw: room.text,
    x: room.x,
    y: room.y,
    areaSqm: area,
    perimeterM: perimeter,
    estimatedDim
  });
}

// ---------- Extract walls (lines + polylines) in floorplan area ----------
const lines = [];
const polylines = [];
for (const e of entities) {
  if (e.type === 'LINE') {
    const x1 = e.startPoint?.x, y1 = e.startPoint?.y;
    const x2 = e.endPoint?.x, y2 = e.endPoint?.y;
    if (x1 != null && (inArea(x1, y1) || inArea(x2, y2))) {
      lines.push({ x1, y1, x2, y2, layer: e.layer });
    }
  } else if (e.type === 'LWPOLYLINE' && e.vertices) {
    const verts = e.vertices.map(v => ({ x: v.x, y: v.y })).filter(v => v.x != null);
    if (verts.length > 1 && verts.some(v => inArea(v.x, v.y))) {
      polylines.push({ verts, closed: e.closed, layer: e.layer });
    }
  }
}

// ---------- Extract dimension annotations ----------
const dimensions = [];
for (const e of entities) {
  if (e.type !== 'DIMENSION') continue;
  const x = e.definitionPoint?.x;
  const y = e.definitionPoint?.y;
  if (x == null || !inArea(x, y)) continue;
  dimensions.push({
    x, y,
    measurement: e.measurement,
    text: e.text || '',
    type: e.dimensionType
  });
}

console.log(`[parse-dwg] In floorplan area: rooms=${rooms.length}, lines=${lines.length}, polylines=${polylines.length}, dimensions=${dimensions.length}`);

// ---------- Render SVG ----------
function buildSvg() {
  if (!rooms.length) return null;

  const padding = 1000;
  const xMin = X_MIN - padding;
  const xMax = X_MAX + padding;
  const yMin = Y_MIN - padding;
  const yMax = Y_MAX + padding;
  const dwgW = xMax - xMin;
  const dwgH = yMax - yMin;
  const SVG_W = 1100;
  const scale = SVG_W / dwgW;
  const SVG_H = Math.round(dwgH * scale);

  const tx = x => ((x - xMin) * scale).toFixed(1);
  const ty = y => ((yMax - y) * scale).toFixed(1); // flip Y axis

  let s = `<svg xmlns="http://www.w3.org/2000/svg" width="${SVG_W}" height="${SVG_H}" viewBox="0 0 ${SVG_W} ${SVG_H}" style="background:#fff">
<style>
  .wall { stroke: #2a2a2a; stroke-width: 1.4; fill: none; }
  .poly { stroke: #555; stroke-width: 0.8; fill: none; }
  .room-name { font-family: -apple-system,"PingFang SC",sans-serif; font-size: 16px; font-weight: 700; fill: #c0392b; text-anchor: middle; }
  .area-text { font-family: -apple-system,"PingFang SC",sans-serif; font-size: 11px; fill: #444; text-anchor: middle; }
</style>
`;
  for (const ln of lines) {
    s += `<line class="wall" x1="${tx(ln.x1)}" y1="${ty(ln.y1)}" x2="${tx(ln.x2)}" y2="${ty(ln.y2)}"/>\n`;
  }
  for (const pl of polylines) {
    const pts = pl.verts.map(v => `${tx(v.x)},${ty(v.y)}`).join(' ');
    const tag = pl.closed ? 'polygon' : 'polyline';
    s += `<${tag} class="poly" points="${pts}"/>\n`;
  }
  for (const r of rooms) {
    s += `<text class="room-name" x="${tx(r.x)}" y="${ty(r.y)}">${r.name}</text>\n`;
    if (r.areaSqm) {
      s += `<text class="area-text" x="${tx(r.x)}" y="${ty(r.y - 400)}">面积 ${r.areaSqm}㎡ · 周长 ${r.perimeterM ?? '?'}m</text>\n`;
    }
  }
  s += `</svg>`;
  return s;
}

const svgContent = buildSvg();

// ---------- Build summary ----------
function buildSummary() {
  const lines2 = [];
  lines2.push('=== DWG 户型图解析摘要 ===');
  lines2.push(`源文件: ${path.basename(inputPath)}`);
  lines2.push(`实体总数: ${entities.length}`);
  lines2.push(`平面图区域: 找到 ${rooms.length} 个房间`);
  lines2.push('');
  lines2.push('| 房间 | 面积(㎡) | 周长(m) | 估算长×宽(m) | 形状 |');
  lines2.push('|------|----------|---------|--------------|------|');
  for (const r of rooms) {
    let dimStr = '-';
    let shape = '-';
    if (r.estimatedDim) {
      if (r.estimatedDim.shape === 'rectangular') {
        dimStr = `${r.estimatedDim.a} × ${r.estimatedDim.b}`;
        shape = '矩形';
      } else {
        shape = '不规则';
      }
    }
    lines2.push(`| ${r.name} | ${r.areaSqm ?? '-'} | ${r.perimeterM ?? '-'} | ${dimStr} | ${shape} |`);
  }
  const total = rooms.reduce((acc, r) => acc + (r.areaSqm || 0), 0);
  lines2.push('');
  lines2.push(`房间面积合计: ${total.toFixed(1)}㎡（不含过道/玄关/墙体厚度）`);
  return lines2.join('\n');
}

const summary = buildSummary();

// ---------- Write outputs ----------
const result = {
  meta: {
    inputFile: inputPath,
    parsedAt: new Date().toISOString(),
    totalEntities: entities.length,
    floorplanArea: X_MIN != null ? { xMin: X_MIN, xMax: X_MAX, yMin: Y_MIN, yMax: Y_MAX } : null,
  },
  rooms,
  walls: { lines: lines.length, polylines: polylines.length },
  dimensions: { count: dimensions.length, sample: dimensions.slice(0, 10) },
  allTexts: allTexts.length,
};

fs.writeFileSync(path.join(outputDir, 'dwg-data.json'), JSON.stringify({
  ...result,
  // 完整数据
  fullLines: lines,
  fullPolylines: polylines,
  fullDimensions: dimensions,
  fullTexts: allTexts,
}, (k, v) => typeof v === 'bigint' ? Number(v) : v, 2));

fs.writeFileSync(path.join(outputDir, 'rooms.json'), JSON.stringify(rooms, null, 2));

if (svgContent) {
  fs.writeFileSync(path.join(outputDir, 'floorplan.svg'), svgContent);
  const html = `<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>${baseName} 户型图</title>
<style>body{margin:0;padding:24px;font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f5f0}h1{font-size:18px;margin:0 0 8px}p{color:#666;font-size:13px;margin:0 0 16px}pre{background:#fff;padding:12px;border-radius:6px;font-size:12px;overflow:auto}</style>
</head><body>
<h1>${baseName} · 真实户型图（从 DWG 自动渲染）</h1>
<p>红色 = 房间名（DWG 标注）· 灰色细线 = 墙体 / 家具 / 标注线 · 数据来自激光复尺，比示意图准</p>
${svgContent}
<h2 style="font-size:15px;margin-top:24px">房间面积一览</h2>
<pre>${summary}</pre>
</body></html>`;
  fs.writeFileSync(path.join(outputDir, 'floorplan.html'), html);
}

fs.writeFileSync(path.join(outputDir, 'summary.txt'), summary);

console.log('\n' + summary);
console.log(`\n[parse-dwg] Done. Outputs in: ${outputDir}`);
console.log(`[parse-dwg]   - dwg-data.json    (full structured data)`);
console.log(`[parse-dwg]   - rooms.json       (just rooms — feed to agent)`);
console.log(`[parse-dwg]   - floorplan.svg    (rendered SVG)`);
console.log(`[parse-dwg]   - floorplan.html   (open in browser)`);
console.log(`[parse-dwg]   - summary.txt      (human-readable summary)`);
