// Step 1 of the README demo: run the real extension and the real helper through the whole flow on the
// stand-in pages in ./pages, and save a screenshot of each state plus where the clicks land. compose.py
// turns these into docs/demo/out/demo.mp4 and demo.gif.
//
//   node docs/demo/capture.js        (then: python3 docs/demo/compose.py)
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const EXT = path.join(ROOT, "browser", "extension");
const OUT = path.join(__dirname, "out", "frames");
const PY = process.env.PYTHON || "python3";
const W = 1280, PAGE_H = 736;          // the browser's page area; compose.py draws the browser bar above it
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 20000) {
  const end = Date.now() + ms;
  for (;;) { const v = await fn(); if (v) return v; if (Date.now() > end) throw new Error("timed out"); await sleep(200); }
}
const box = async (page, sel) => { const b = await page.locator(sel).boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };

(async () => {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "stockroom-demo-"));
  const home = path.join(tmp, "home");
  const lib = path.join(home, "Documents", "Stockroom");
  const profile = path.join(tmp, "profile");
  fs.mkdirSync(path.join(home, ".config", "chromium"), { recursive: true });
  const env = { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, ".config"), KPART_LIB_DIR: lib,
                GIT_AUTHOR_NAME: "demo", GIT_AUTHOR_EMAIL: "demo@example.com",
                GIT_COMMITTER_NAME: "demo", GIT_COMMITTER_EMAIL: "demo@example.com" };
  execFileSync(PY, [path.join(ROOT, "tests", "fixtures", "vendor_zips.py"), path.join(tmp, "zips")]);
  execFileSync(PY, [path.join(ROOT, "tools", "kpart.py"), "--init", "--lib-dir", lib], { env });
  execFileSync("git", ["init", "-q", "-b", "main", lib]);
  execFileSync("git", ["-C", lib, "add", "-A"]);
  execFileSync("git", ["-C", lib, "commit", "-q", "-m", "Stockroom"], { env });
  execFileSync(PY, ["-c", `
import sys; sys.path[:0] = [${JSON.stringify(path.join(ROOT, "setup"))}, ${JSON.stringify(path.join(ROOT, "tools"))}]
import install
class K: python = sys.executable; major = 10; version = (10, 0, 0); cli = "kicad-cli"
ctx = install.Ctx(K(), dry=False); ctx.say = lambda m: None
install.step_browser(ctx)
`], { env });
  const manifest = path.join(home, ".config", "chromium", "NativeMessagingHosts", "com.gbradham.stockroom.json");
  fs.mkdirSync(path.join(profile, "NativeMessagingHosts"), { recursive: true });
  fs.copyFileSync(manifest, path.join(profile, "NativeMessagingHosts", path.basename(manifest)));

  const port = 18000 + Math.floor(Math.random() * 2000);
  const server = spawn(PY, [path.join(ROOT, "tests", "e2e", "server.py"), String(port),
    path.join(tmp, "zips", "snapmagic.zip"), path.join(__dirname, "pages")], { stdio: "inherit" });
  await sleep(500);
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true, channel: "chromium", env, deviceScaleFactor: 2,
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`,
      `--host-resolver-rules=MAP *.digikey.com 127.0.0.1:${port}, MAP *.snapeda.com 127.0.0.1:${port}`],
  });
  const meta = { port };
  try {
    const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
    const extId = sw.url().split("/")[2];

    const product = await ctx.newPage();
    await product.setViewportSize({ width: W, height: PAGE_H });
    await product.goto(`http://www.digikey.com:${port}/en/products/detail/raspberry-pi/RP2040/14306010`);
    await product.waitForLoadState("networkidle");
    await product.screenshot({ path: path.join(OUT, "product.png") });
    meta.productTitle = await product.title();
    const tab = await sw.evaluate(async () => (await chrome.tabs.query({ url: "*://www.digikey.com/*" }))[0].id);

    const popup = await ctx.newPage();
    await popup.setViewportSize({ width: 360, height: 600 });
    await popup.goto(`chrome-extension://${extId}/popup.html?tab=${tab}`);
    await until(async () => (await popup.textContent("#helper")) === "ready");
    await sleep(300);
    const popupH = await popup.evaluate(() => Math.ceil(document.body.getBoundingClientRect().height));
    await popup.setViewportSize({ width: 360, height: popupH });
    await popup.screenshot({ path: path.join(OUT, "popup.png") });
    meta.popup = { h: popupH, library: await box(popup, "#library"),
                   store: await box(popup, 'input[value="model"]'), go: await box(popup, "#go") };

    const sitePromise = ctx.waitForEvent("page", (p) => p.url().includes("snapeda.com"));
    await popup.click("#go").catch(() => {});
    const site = await sitePromise;
    await site.setViewportSize({ width: W, height: PAGE_H });
    await site.waitForLoadState("networkidle");
    await site.screenshot({ path: path.join(OUT, "site.png") });
    meta.siteTitle = await site.title();
    meta.download = await box(site, "#download-kicad");
    meta.badgeWaiting = await sw.evaluate(() => chrome.action.getBadgeText({}));
    await site.click("#download-kicad");
    await until(() => sw.evaluate(async () => (await chrome.storage.local.get("last")).last));
    meta.badgeDone = await sw.evaluate(() => chrome.action.getBadgeText({}));

    const done = await ctx.newPage();
    await done.setViewportSize({ width: 360, height: 600 });
    await done.goto(`chrome-extension://${extId}/popup.html?tab=${tab}`);
    await until(async () => /Added/.test(await done.textContent("#status-text")));
    await until(async () => (await done.textContent("#helper")) === "ready");
    await sleep(300);
    const doneH = await done.evaluate(() => Math.ceil(document.body.getBoundingClientRect().height));
    await done.setViewportSize({ width: 360, height: Math.min(doneH, 600) });
    await done.screenshot({ path: path.join(OUT, "popup-done.png") });
    meta.doneH = Math.min(doneH, 600);

    // what's now in the Stockroom: real output, shown as a terminal in the last scene
    const list = execFileSync(PY, [path.join(ROOT, "tools", "kpart.py"), "--list", "--lib-dir", lib], { env }).toString();
    const log = execFileSync("git", ["-C", lib, "log", "--oneline", "-2"]).toString().replace(/^[0-9a-f]+ /gm, "");
    const files = [];
    for (const d of ["Symbols", "Footprints", "3D Models", "Datasheets"]) {
      const walk = (rel) => {
        for (const f of fs.readdirSync(path.join(lib, rel)).sort()) {
          if (f === ".gitkeep") continue;
          const r = path.join(rel, f);
          if (fs.statSync(path.join(lib, r)).isDirectory()) walk(r); else files.push(r);
        }
      };
      walk(d);
    }
    const term = await ctx.newPage();
    await term.setViewportSize({ width: W, height: PAGE_H + 64 });
    const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
    const prompt = '<span class="p">~ $</span> ';
    await term.setContent(`<html><body style="margin:0;background:#0d1117;font:20px/1.55 'JetBrains Mono',monospace;color:#c9d1d9">
      <div style="height:44px;background:#161b22;display:flex;align-items:center;gap:9px;padding:0 18px">
        <i style="width:13px;height:13px;border-radius:50%;background:#ff5f57"></i><i style="width:13px;height:13px;border-radius:50%;background:#febc2e"></i>
        <i style="width:13px;height:13px;border-radius:50%;background:#28c840"></i><span style="margin-left:14px;color:#8b949e;font-size:16px">Terminal</span></div>
      <pre style="margin:0;padding:26px 34px;white-space:pre-wrap"><style>.p{color:#7ee787}.c{color:#fbbf24}.d{color:#8b949e}</style>${prompt}<span class="c">kpart --list</span>
${esc(list)}
${prompt}<span class="c">ls -R ~/Documents/Stockroom</span>
${files.map((f) => esc(f)).join("\n")}

${prompt}<span class="c">git -C ~/Documents/Stockroom log --oneline</span>
${esc(log)}</pre></body></html>`);
    await term.screenshot({ path: path.join(OUT, "terminal.png") });

    fs.writeFileSync(path.join(OUT, "meta.json"), JSON.stringify(meta, null, 2));
    console.log("captured:", fs.readdirSync(OUT).join(", "));
  } finally {
    await ctx.close();
    server.kill();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
})().catch((e) => { console.error(e); process.exit(1); });
