// Add to Stockroom: background worker. The popup closes as soon as a new tab opens, so the job it starts lives
// here: download the datasheet, wait for the ECAD zip you download from Ultra Librarian / SnapMagic / SamacSys,
// then hand both to the local helper (kicad-setup's kpart_host.py) and show the result on the toolbar icon.

const HOST = "com.gbradham.kicad_setup";
const JOB_TTL_MS = 30 * 60 * 1000;
const ECAD_SOURCES = /ultralibrarian\.com|snapeda\.com|snapmagic\.com|componentsearchengine\.com|samacsys|mouser\.|digikey\./i;

const native = (msg) => new Promise((resolve) => {
  chrome.runtime.sendNativeMessage(HOST, msg, (reply) => {
    if (chrome.runtime.lastError) {
      resolve({ ok: false, error: "The kicad-setup helper isn't reachable (" + chrome.runtime.lastError.message +
        "). Run the kicad-setup installer, then restart the browser.", noHost: true });
    } else resolve(reply || { ok: false, error: "no reply from the helper" });
  });
});

const getState = async () => (await chrome.storage.local.get(["job", "last"]));
const setJob = (job) => chrome.storage.local.set({ job });
const badge = (text, color) => {
  chrome.action.setBadgeText({ text });
  if (color) chrome.action.setBadgeBackgroundColor({ color });
};

function notify(title, message) {
  chrome.notifications.create({ type: "basic", iconUrl: "icons/icon128.png", title, message: message.slice(0, 400) });
}

const norm = (s) => (s || "").toLowerCase().replace(/[^a-z0-9]/g, "");

function looksLikeOurZip(item, job) {
  if (!/\.zip$/i.test(item.filename || "") && !/zip/i.test(item.mime || "")) return false;
  if (job.datasheetDownloadId === item.id) return false;
  const where = [item.url, item.finalUrl, item.referrer].join(" ");
  const name = norm((item.filename || "").split(/[\\/]/).pop());
  return ECAD_SOURCES.test(where) || (job.meta.mpn && name.includes(norm(job.meta.mpn)));
}

async function startJob(job) {
  job.started = Date.now();
  job.status = "waiting";
  job.zip = job.zip || null;
  if (job.want.includes("datasheet") && job.meta.datasheet_url && !job.datasheetFile) {
    try {
      const safe = (job.meta.mpn || "datasheet").replace(/[^A-Za-z0-9._+-]+/g, "_");
      job.datasheetDownloadId = await chrome.downloads.download({
        url: job.meta.datasheet_url, filename: "kicad-setup/" + safe + ".pdf",
        conflictAction: "overwrite", saveAs: false,
      });
    } catch (e) { job.datasheetError = String(e); }
  }
  await setJob(job);
  const needsZip = job.want.some((w) => w !== "datasheet");
  if (needsZip && !job.zip) {
    badge("…", "#2563eb");
    if (job.sourceUrl) await chrome.tabs.create({ url: job.sourceUrl });
  } else {
    await finishJob();
  }
}

async function waitForDatasheet(job) {
  if (job.datasheetFile || job.datasheetDownloadId == null) return;
  for (let i = 0; i < 60; i++) {
    const [item] = await chrome.downloads.search({ id: job.datasheetDownloadId });
    if (!item) return;
    if (item.state === "complete") { job.datasheetFile = item.filename; return; }
    if (item.state === "interrupted") { job.datasheetError = item.error || "download interrupted"; return; }
    await new Promise((r) => setTimeout(r, 1000));
  }
}

let finishing = false;
async function finishJob() {
  if (finishing) return;
  finishing = true;
  try {
    const { job } = await getState();
    if (!job) return;
    await waitForDatasheet(job);
    job.status = "importing";
    await setJob(job);
    badge("…", "#7c3aed");
    const reply = await native({
      cmd: "import", zip: job.zip, datasheet_file: job.datasheetFile || null, library: job.library,
      want: job.want, meta: job.meta, overwrite: job.overwrite, commit: job.commit, push: job.push,
    });
    if (job.datasheetDownloadId != null && reply.ok) {
      chrome.downloads.removeFile(job.datasheetDownloadId).catch(() => {});
      chrome.downloads.erase({ id: job.datasheetDownloadId });
    }
    const last = { when: Date.now(), mpn: job.meta.mpn, library: job.library, reply };
    if (job.datasheetError && reply.ok) (reply.notes = reply.notes || []).push("datasheet download failed: " + job.datasheetError);
    await chrome.storage.local.set({ last });
    await chrome.storage.local.remove("job");
    if (reply.ok) {
      badge("✓", "#16a34a");
      const rows = [["Symbol", reply.symbols], ["Footprint", reply.footprints], ["3D model", reply.models],
                    ["Datasheet", reply.datasheet && [reply.datasheet]]]
        .filter(([, v]) => v && v.length).map(([k, v]) => k + ": " + v.join(", "));
      const lines = rows.join("\n") || "Nothing new: it's already in the library.";
      notify("Added " + (job.meta.mpn || "part") + " to " + job.library, lines + (reply.git ? "\n" + reply.git : ""));
    } else {
      badge("!", "#dc2626");
      notify("Couldn't add " + (job.meta.mpn || "the part"), reply.error || "unknown error");
    }
  } finally {
    finishing = false;
  }
}

chrome.downloads.onChanged.addListener(async (delta) => {
  if (!delta.state || delta.state.current !== "complete") return;
  const { job } = await getState();
  if (!job || job.status !== "waiting") return;
  if (Date.now() - job.started > JOB_TTL_MS) {
    await chrome.storage.local.remove("job");
    badge("", null);
    return;
  }
  const [item] = await chrome.downloads.search({ id: delta.id });
  if (!item || item.id === job.datasheetDownloadId) return;
  if (job.zip || !looksLikeOurZip(item, job)) return;
  job.zip = item.filename;
  await setJob(job);
  await finishJob();
});

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  (async () => {
    if (msg.type === "start") { await startJob(msg.job); respond({ ok: true }); }
    else if (msg.type === "cancel") { await chrome.storage.local.remove("job"); badge("", null); respond({ ok: true }); }
    else if (msg.type === "seen") { badge("", null); respond({ ok: true }); }
    else if (msg.type === "native") respond(await native(msg.msg));
    else respond({ ok: false, error: "unknown message" });
  })();
  return true;   // respond asynchronously
});
