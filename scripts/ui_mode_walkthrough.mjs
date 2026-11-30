#!/usr/bin/env node
/**
 * 走查脚本：改 mode 后立刻看校时单 mode 列、设备 local、剩余旁读、拨/拧入口可用性。
 *
 * 不依赖浏览器二进制：用 jsdom 起真实 DOM，把 src 里的真实 React 页面组件
 * 直接打包进来，对着真跑着的后端渲染、点击、读回 DOM 文本。验的是用户看到的格子。
 *
 * 跑法：node /workspace/scripts/ui_mode_walkthrough.mjs
 */
import { createRequire } from "node:module";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const require = createRequire(import.meta.url);
const esbuild = require("/workspace/frontend/node_modules/esbuild");
const { JSDOM } = require("/workspace/frontend/node_modules/jsdom");

const FRONTEND = "/workspace/frontend";
const BACKEND = "/workspace/backend";
const PORT = 12510;
const BASE = `http://127.0.0.1:${PORT}/api`;

let failures = 0;
function assert(cond, label, detail = "") {
  const ok = !!cond;
  if (!ok) failures++;
  console.log((ok ? "  ✅ " : "  ❌ ") + label + (!ok && detail !== "" ? `  [${detail}]` : ""));
}

async function waitHealth() {
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${BASE}/%E5%81%A5%E5%BA%B7`)).ok) return;
    } catch {}
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("后端没起来");
}

const realFetch = globalThis.fetch;
async function api(p, method = "GET", body) {
  const r = await realFetch(BASE + encodeURI(p), {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const t = await r.text();
  const d = t ? JSON.parse(t) : null;
  if (!r.ok) throw new Error(`${method} ${p} -> ${r.status} ${t}`);
  return d;
}

const tick = (ms = 150) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => (s || "").replace(/\s+/g, "");
const bodyText = (host) => host.document.body.textContent || "";

const API_BASE = `http://127.0.0.1:${PORT}/api`;
const fetchShim = (u, o) => realFetch(String(u).replace(/^\/api/, API_BASE), o);

function click(host, el) {
  el.dispatchEvent(new host.Event("click", { bubbles: true }));
}
function setSelect(host, el, value) {
  el.value = value;
  el.dispatchEvent(new host.Event("change", { bubbles: true }));
}

function mountPage(dom, node, name) {
  const mod = require(outfileRef.path);
  return mod.mount(dom.window, node, name);
}

let outfileRef = { path: "" };

async function main() {
  const dbdir = mkdtempSync(path.join(tmpdir(), "tsui-"));
  const proc = spawn(
    "/tmp/tsvenv/bin/python",
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(PORT), "--log-level", "warning"],
    { cwd: BACKEND, env: { ...process.env, TIMESLEW_DB: path.join(dbdir, "timeslew.db") }, stdio: "ignore" }
  );
  try {
    await waitHealth();

    const outfile = path.join(dbdir, "ui.cjs");
    outfileRef.path = outfile;
    await esbuild.build({
      entryPoints: [path.join(FRONTEND, "..", "scripts", "ui_test_entry.jsx")],
      bundle: true,
      format: "cjs",
      platform: "node",
      outfile,
      absWorkingDir: FRONTEND,
      nodePaths: [path.join(FRONTEND, "node_modules")],
      loader: { ".jsx": "jsx", ".js": "jsx" },
      define: { "process.env.NODE_ENV": '"development"' },
      logLevel: "error",
    });

    const dom = new JSDOM(`<!doctype html><html><body></body></html>`, {
      url: `http://127.0.0.1:${PORT}/`,
      pretendToBeVisual: true,
    });
    const host = dom.window;
    // api.js 用全局 fetch：把 /api 转到真后端。React 的 DOM 也由挂载时注入的 document 决定。
    globalThis.fetch = fetchShim;
    globalThis.window = host;
    globalThis.document = host.document;
    globalThis.Event = host.Event;
    globalThis.MouseEvent = host.MouseEvent;

    // ---- 夹具：缓变单拧一截（3000 目标，拧一次剩 2500）----
    await api("/源钟/1", "PATCH", { offset_ms: 3000 });
    const t = await api("/校时单", "POST", { device_id: 1, source_id: 1, mode: "缓变" });
    await api(`/拧表/${t.id}`, "POST", { apply_ms: 500 });
    const devBefore = await api("/设备/1");

    console.log("\n[UI 1] 改模前：校时单 mode 列 / local / 剩余 / 轨灯");
    const root1 = mountPage(dom, host.document.body, "Syncs");
    await tick();
    let text = bodyText(host);
    assert(norm(text).includes("缓变"), "mode 列显示 缓变");
    assert(norm(text).includes("2500ms") || norm(text).includes("2500"), "剩余旁读显示 2500", text.slice(0, 120));
    assert(norm(text).includes(String(devBefore.local_ms)), "local 旁读与设备 local 同值");
    assert(/拨表灰/.test(norm(text)) && /拧表现役/.test(norm(text)), "改模前：拧表现役、拨表灰", text.slice(0, 80));

    console.log("\n[UI 2] 保进度改模后立刻看同屏各格");
    const policySelect = [...host.document.querySelectorAll("select")].find((s) =>
      [...s.options].some((o) => o.value === "保留进度")
    );
    assert(policySelect, "行上有「进度去留」下拉");
    setSelect(host, policySelect, "保留进度");
    await tick();
    const changeBtn = [...host.document.querySelectorAll("button")].find((b) => b.textContent.trim() === "改模");
    assert(changeBtn && !changeBtn.disabled, "改模按钮可点");
    click(host, changeBtn);
    await tick(300);
    text = bodyText(host);
    assert(norm(text).includes("缓变→步进"), "mode 列显示 缓变→步进", text.slice(0, 200));
    assert(norm(text).includes("2500"), "剩余旁读仍 2500（保进度）");
    assert(/拨表现役/.test(norm(text)), "新拨表轨灯=现役");
    assert(/拧表灰/.test(norm(text)), "旧拧表轨灯=灰");
    const devAfter = await api("/设备/1");
    assert(devAfter.local_ms === devBefore.local_ms, "改模不动设备 local", `${devBefore.local_ms}->${devAfter.local_ms}`);
    assert(norm(text).includes(String(devAfter.local_ms)), "local 旁读跟随设备 local");

    console.log("\n[UI 3] 拨/拧入口可用性（改模后立刻看）");
    root1.unmount();
    const root2 = mountPage(dom, host.document.body, "Slews");
    await tick();
    const slewBtn = [...host.document.querySelectorAll("button")].find((b) => b.textContent.includes("拧 500ms"));
    assert(slewBtn && slewBtn.disabled, "旧拧轨入口已灰（disabled）");
    assert(norm(bodyText(host)).includes("现役轨不是缓变"), "拧表页提示现役轨不是缓变");
    root2.unmount();
    const root3 = mountPage(dom, host.document.body, "Steps");
    await tick();
    const stepBtn = [...host.document.querySelectorAll("button")].find((b) => b.textContent.includes("执行步进"));
    assert(stepBtn && !stepBtn.disabled, "一次拨到目标入口可点（新轨）");
    click(host, stepBtn);
    await tick(300);
    const afterStep = await api(`/校时单/${t.id}/进度`);
    assert(afterStep.local_ms === afterStep.target_ms && afterStep.remaining_ms === 0,
      "点一次拨到目标后 local=target、剩余=0", `${afterStep.local_ms}/${afterStep.target_ms}/${afterStep.remaining_ms}`);
    root3.unmount();

    console.log("\n[UI 4] 作废臂：作废后再开新单，剩余旁读无旧值");
    await api(`/校时单/${t.id}/收口`, "POST");
    const t2 = await api("/校时单", "POST", { device_id: 1, source_id: 1, mode: "步进" });
    const root4 = mountPage(dom, host.document.body, "Syncs");
    await tick();
    const sel2 = [...host.document.querySelectorAll("select")].find((s) =>
      [...s.options].some((o) => o.value === "作废进度")
    );
    setSelect(host, sel2, "作废进度");
    await tick();
    const btns = [...host.document.querySelectorAll("button")].filter((b) => b.textContent.trim() === "改模");
    const rowBtn = btns.find((b) => !b.disabled);
    assert(rowBtn, "作废臂改模按钮可点");
    click(host, rowBtn);
    await tick(300);
    text = bodyText(host);
    assert(norm(text).includes("步进→缓变"), "作废后 mode 列 步进→缓变");
    assert(norm(text).includes("已清空"), "作废后剩余旁读显示 已清空", text.slice(0, 300));
    assert(/拨表灰/.test(norm(text)) && /拧表灰/.test(norm(text)), "作废后两轨灯皆灰");
    const pro2 = await api(`/校时单/${t2.id}/进度`);
    assert(pro2.remaining_ms === null && pro2.active_track === null, "作废后读模型：剩余空、无现役轨");
    root4.unmount();

    // 再开新单，剩余旁读干净无旧值（用 source 1，offset 3000）
    const fresh = await api("/校时单", "POST", { device_id: 1, source_id: 1, mode: "缓变" });
    assert(fresh.remaining_ms === 3000, "再开新单剩余=3000，干净无旧值", fresh.remaining_ms);
    assert(fresh.mode_changed_at === null && fresh.progress_policy === null, "新单无旧改模痕迹");

    console.log(`\nUI 走查${failures === 0 ? "通过" : `有 ${failures} 项未过`}。`);
  } finally {
    rmSync(dbdir, { recursive: true, force: true });
    proc.kill();
    process.exitCode = failures === 0 ? 0 : 1;
  }
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
