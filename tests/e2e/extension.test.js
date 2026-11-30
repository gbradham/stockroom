// End-to-end test of the "Add to KiCad" extension: real Chromium with the extension loaded, the real helper
// (tools/kpart_host.py) registered the way the installer does it, and stand-in DigiKey / Mouser / SnapMagic
// pages served locally. Needs Node, Playwright with Chromium, and Python 3.
//
//   node tests/e2e/extension.test.js [--screenshots DIR]
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const assert = require("assert");

const ROOT = path.resolve(__dirname, "..", "..");
const EXT = path.join(ROOT, "browser", "extension");
const PY = process.env.PYTHON || "python3";
const shotsArg = process.argv.indexOf("--screenshots");
const SHOTS = shotsArg > 0 ? process.argv[shotsArg + 1] : null;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(what, fn, ms = 20000) {
  const end = Date.now() + ms;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) throw new Error("timed out waiting for " + what);
    await sleep(250);
  }
}
const read = (p) => (fs.existsSync(p) ? fs.readFileSync(p, "utf8") : "");

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "kicad-ext-"));
  const home = path.join(tmp, "home");
  const lib = path.join(home, "Documents", "Stockroom");
  const profile = path.join(tmp, "profile");
  fs.mkdirSync(path.join(home, ".config", "chromium"), { recursive: true });
  execFileSync(PY, [path.join(ROOT, "tests", "fixtures", "vendor_zips.py"), path.join(tmp, "zips")]);

  // register the helper as the installer's browser step does, for this fake home and the test profile
  const env = { ...process.env, HOME: home, XDG_CONFIG_HOME: path.join(home, ".config"), KPART_LIB_DIR: lib,
                GIT_AUTHOR_NAME: "t", GIT_AUTHOR_EMAIL: "t@t", GIT_COMMITTER_NAME: "t", GIT_COMMITTER_EMAIL: "t@t" };
  // a Stockroom without a sync repo: a local git repo, so Commit works and Push is unavailable
  execFileSync(PY, [path.join(ROOT, "tools", "kpart.py"), "--init", "--lib-dir", lib], { env });
  execFileSync("git", ["init", "-q", lib]);
  execFileSync(PY, ["-c", `
import sys; sys.path[:0] = [${JSON.stringify(path.join(ROOT, "setup"))}, ${JSON.stringify(path.join(ROOT, "tools"))}]
import install
class K: python = sys.executable; major = 10; version = (10, 0, 0); cli = "kicad-cli"
ctx = install.Ctx(K(), dry=False); ctx.say = lambda m: None
install.step_browser(ctx)
`], { env, stdio: "inherit" });
  const manifest = path.join(home, ".config", "chromium", "NativeMessagingHosts", "com.gbradham.stockroom.json");
  assert(fs.existsSync(manifest), "installer wrote the native host manifest");
  fs.mkdirSync(path.join(profile, "NativeMessagingHosts"), { recursive: true });
  fs.copyFileSync(manifest, path.join(profile, "NativeMessagingHosts", path.basename(manifest)));

  const port = 18000 + Math.floor(Math.random() * 2000);
  const server = spawn(PY, [path.join(__dirname, "server.py"), String(port), path.join(tmp, "zips", "snapmagic.zip")],
    { stdio: "inherit" });
  await sleep(500);

  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true,
    channel: "chromium",   // the new headless mode, which runs extensions
    env,
    args: [
      `--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`,
      `--host-resolver-rules=MAP *.digikey.com 127.0.0.1:${port}, MAP *.mouser.com 127.0.0.1:${port}, MAP *.snapeda.com 127.0.0.1:${port}`,
    ],
    deviceScaleFactor: SHOTS ? 2 : 1,
  });
  let failed = false;
  try {
    const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
    const extId = sw.url().split("/")[2];
    assert.strictEqual(extId, "dmpchcbnimhpadhmeeondheidpgkcfeh", "fixed extension ID from the manifest key");

    // ---- DigiKey: everything, into a new library, models from SnapMagic
    const dk = await ctx.newPage();
    await dk.goto(`http://www.digikey.com:${port}/en/products/detail/raspberry-pi/RP2040/14306010`);
    const dkTab = await sw.evaluate(async () => (await chrome.tabs.query({ url: "*://www.digikey.com/*" }))[0].id);
    const popup = await ctx.newPage();
    await popup.setViewportSize({ width: 360, height: 720 });
    await popup.goto(`chrome-extension://${extId}/popup.html?tab=${dkTab}`);
    await until("helper ready", async () => (await popup.textContent("#helper")) === "ready");
    assert.strictEqual(await popup.textContent("h1"), "Add to Stockroom");
    assert(await popup.isDisabled("#push"), "Push is off when the Stockroom has no sync repo");
    assert(await popup.isEnabled("#commit"), "Commit works in a local Stockroom");
    assert.strictEqual(await popup.inputValue("#mpn"), "RP2040");
    assert.strictEqual(await popup.inputValue("#manufacturer"), "Raspberry Pi");
    assert.strictEqual(await popup.inputValue("#distributor"), "DigiKey");
    assert.strictEqual(await popup.inputValue("#distributorPn"), "2648-RP2040TR13CT-ND");
    assert.match(await popup.inputValue("#datasheet"), /rp2040\.pdf$/);
    assert.strictEqual(await popup.textContent('em[data-for="snapmagic"]'), "on this page");
    assert(await popup.isChecked('input[value="snapmagic"]'), "the page's own source is preselected");
    if (SHOTS) await popup.screenshot({ path: path.join(SHOTS, "popup-digikey.png"), fullPage: true });

    await popup.selectOption("#library", "__new__");
    await popup.fill("#new-lib-name", "Power");
    await popup.click("#new-lib-create");
    await until("new library", async () => (await popup.inputValue("#library")) === "Power");
    assert(fs.existsSync(path.join(lib, "Symbols", "Power.kicad_sym")), "Power library created");
    assert.match(await popup.textContent("#go"), /Get models from SnapMagic/);

    const snapPage = ctx.waitForEvent("page", (p) => p.url().includes("snapeda.com"));
    await popup.click("#go").catch(() => {});          // the popup closes itself after starting the job
    const snap = await snapPage;
    await snap.waitForLoadState();
    assert.strictEqual(await sw.evaluate(() => chrome.action.getBadgeText({})), "…");
    await snap.click("#download-kicad");

    const power = path.join(lib, "Symbols", "Power.kicad_sym");
    await until("import into Power", () => read(power).includes('"Power:QFN50P700X700X90-57N"'));
    const sym = read(power);
    for (const want of ['"MPN"', '"RP2040"', '"DigiKey"', '"2648-RP2040TR13CT-ND"', "${STOCKROOM_LIB}/Datasheets/RP2040.pdf", '"Datasheet URL"']) {
      assert(sym.includes(want), "symbol has " + want);
    }
    assert(fs.existsSync(path.join(lib, "Footprints", "Power.pretty", "QFN50P700X700X90-57N.kicad_mod")), "footprint stored");
    assert(fs.existsSync(path.join(lib, "3D Models", "RP2040.step")), "3D model stored");
    assert(read(path.join(lib, "Datasheets", "RP2040.pdf")).startsWith("%PDF"), "datasheet stored in the Stockroom");
    const log = execFileSync("git", ["-C", lib, "log", "--oneline"]).toString();
    assert(/Add RP2040/.test(log), "the import was committed to the Stockroom: " + log);
    const last = await until("result", () => sw.evaluate(async () => (await chrome.storage.local.get("last")).last));
    assert(last.reply.ok, "import reported ok: " + JSON.stringify(last.reply));
    assert.strictEqual(await sw.evaluate(() => chrome.action.getBadgeText({})), "✓");

    // reopening the popup shows the result once
    const again = await ctx.newPage();
    await again.setViewportSize({ width: 360, height: 720 });
    await again.goto(`chrome-extension://${extId}/popup.html?tab=${dkTab}`);
    await until("result notice", async () => /Added RP2040 to Power/.test(await again.textContent("#status-text")));
    await until("helper ready", async () => (await again.textContent("#helper")) === "ready");
    if (SHOTS) await again.screenshot({ path: path.join(SHOTS, "popup-done.png"), fullPage: true });
    await again.close();

    // ---- Mouser: page with no structured data; symbol + footprint only, from the zip already downloaded
    const mo = await ctx.newPage();
    await mo.goto(`http://www.mouser.com:${port}/ProductDetail/358-SC0914-13`);
    const moTab = await sw.evaluate(async () => (await chrome.tabs.query({ url: "*://www.mouser.com/*" }))[0].id);
    const p2 = await ctx.newPage();
    await p2.setViewportSize({ width: 360, height: 720 });
    await p2.goto(`chrome-extension://${extId}/popup.html?tab=${moTab}`);
    await until("helper ready", async () => (await p2.textContent("#helper")) === "ready");
    assert.strictEqual(await p2.inputValue("#mpn"), "SC0914(13)");
    assert.strictEqual(await p2.inputValue("#manufacturer"), "Raspberry Pi");
    assert.strictEqual(await p2.inputValue("#distributor"), "Mouser");
    assert.strictEqual(await p2.inputValue("#distributorPn"), "358-SC0914(13)");
    assert.match(await p2.inputValue("#datasheet"), /mouser\.com\/datasheet\/.*\.pdf$/);
    assert.strictEqual(await p2.textContent('em[data-for="samacsys"]'), "on this page");
    if (SHOTS) await p2.screenshot({ path: path.join(SHOTS, "popup-mouser.png"), fullPage: true });
    assert(!(await p2.isVisible("#new-lib")), "the new-library box stays hidden until chosen");
    const height = await p2.evaluate(() => Math.ceil(document.body.getBoundingClientRect().height));
    assert(height <= 600, "popup fits Chrome's 600px popup height (is " + height + ")");

    await p2.selectOption("#library", "Personal");
    await p2.uncheck('input[value="model"]');
    await p2.uncheck('input[value="datasheet"]');
    await p2.uncheck("#commit");
    const recent = await p2.$$eval("#recent option", (os) => os.map((o) => o.value).filter(Boolean));
    assert(recent.length >= 1, "the downloaded zip is offered as a recent download");
    await p2.click("#recent-box summary");
    await p2.selectOption("#recent", recent[0]);
    assert.match(await p2.textContent("#go"), /^Import /);
    await p2.click("#go");
    const personal = path.join(lib, "Symbols", "Personal.kicad_sym");
    await until("import into Personal", () => read(personal).includes('"Personal:QFN50P700X700X90-57N"'));
    assert(read(personal).includes('"358-SC0914(13)"'), "Mouser part number field");
    assert(read(personal).includes('(symbol "SC0914(13)"'), "the part is named after its MPN");
    assert(!/Datasheets\/SC0914/.test(read(personal)), "no datasheet when unticked");
    console.log("extension e2e: all checks passed");
  } catch (e) {
    failed = true;
    console.error(e);
    const log = path.join(home, ".local", "share", "stockroom", "host.log");
    if (fs.existsSync(log)) console.error("--- host.log\n" + read(log).slice(-3000));
  } finally {
    await ctx.close();
    server.kill();
    if (!failed) fs.rmSync(tmp, { recursive: true, force: true });
  }
  process.exit(failed ? 1 : 0);
})();
