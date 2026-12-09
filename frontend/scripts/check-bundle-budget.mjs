#!/usr/bin/env node
/**
 * 首屏体积预算门禁。
 *
 * 判定口径（与 docs/03-系统架构设计.md §7 保持一致）：
 * - 首屏：index.html 直接引用的 js + css，gzip 后合计 ≤ 120 kB
 * - 单个路由 chunk：gzip 后 ≤ 160 kB（Element Plus 表单/表格密集页允许到这个量级，但不能再涨）
 * - 全量产物：gzip 后合计 ≤ 900 kB（防止无意识地把整包塞进某个 chunk）
 *
 * 用法：在 console 构建后执行 `node ../../scripts/check-bundle-budget.mjs`。
 * 阈值可用环境变量覆盖：BUDGET_FIRST_SCREEN_KB / BUDGET_CHUNK_KB / BUDGET_TOTAL_KB。
 */
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const here = dirname(fileURLToPath(import.meta.url));
const distDir = resolve(here, "..", "apps", "console", "dist");
const assetsDir = join(distDir, "assets");

const limits = {
  firstScreenKb: Number(process.env.BUDGET_FIRST_SCREEN_KB ?? 120),
  chunkKb: Number(process.env.BUDGET_CHUNK_KB ?? 160),
  totalKb: Number(process.env.BUDGET_TOTAL_KB ?? 900),
};

const gzipKb = (file) => gzipSync(readFileSync(file)).length / 1024;

const html = readFileSync(join(distDir, "index.html"), "utf8");
const referenced = [...html.matchAll(/(?:src|href)="\/?assets\/([^"]+)"/g)].map((m) => m[1]);
if (referenced.length === 0) {
  console.error("✗ index.html 里没有引用到任何 assets，构建产物可能不完整");
  process.exit(1);
}

const rows = [];
let firstScreen = 0;
for (const name of referenced) {
  const kb = gzipKb(join(assetsDir, name));
  firstScreen += kb;
  rows.push({ name, kb, kind: "首屏" });
}

let total = firstScreen;
let largest = { name: "", kb: 0 };
for (const name of readdirSync(assetsDir)) {
  if (!/\.(js|css)$/.test(name)) continue;
  const kb = gzipKb(join(assetsDir, name));
  if (!referenced.includes(name)) {
    total += kb;
    rows.push({ name, kb, kind: "路由" });
  }
  if (name.endsWith(".js") && kb > largest.kb) largest = { name, kb };
}

const fmt = (n) => `${n.toFixed(1)} kB`;
const failures = [];
if (firstScreen > limits.firstScreenKb) {
  failures.push(`首屏 ${fmt(firstScreen)} 超过预算 ${limits.firstScreenKb} kB`);
}
if (largest.kb > limits.chunkKb) {
  failures.push(`最大 chunk ${largest.name} ${fmt(largest.kb)} 超过预算 ${limits.chunkKb} kB`);
}
if (total > limits.totalKb) {
  failures.push(`产物合计 ${fmt(total)} 超过预算 ${limits.totalKb} kB`);
}

console.log("体积预算检查（gzip）");
for (const row of rows.sort((a, b) => b.kb - a.kb)) {
  console.log(`  ${row.kind}  ${row.name.padEnd(44)} ${fmt(row.kb).padStart(10)}`);
}
console.log(`  合计：首屏 ${fmt(firstScreen)}（预算 ${limits.firstScreenKb}）／全部 ${fmt(total)}（预算 ${limits.totalKb}）`);

if (failures.length > 0) {
  for (const failure of failures) console.error(`✗ ${failure}`);
  process.exit(1);
}
console.log("✓ 体积预算通过");