// Add to Stockroom: the toolbar popup. Reads the part off the page, lets you pick the library and what to store,
// then hands the job to background.js (the popup closes when the model site's tab opens).

const $ = (id) => document.getElementById(id);
const SOURCES = {
  ultralibrarian: { name: "Ultra Librarian", search: (q) => "https://app.ultralibrarian.com/search?queryText=" + q },
  snapmagic: { name: "SnapMagic", search: (q) => "https://www.snapeda.com/search/?q=" + q },
  samacsys: { name: "SamacSys", search: (q) => "https://componentsearchengine.com/search?term=" + q },
};
const NEW_LIB = "__new__";
let page = { ecad: {} };

const send = (msg) => chrome.runtime.sendMessage(msg);
const native = (msg) => send({ type: "native", msg });
const wants = () => [...document.querySelectorAll('input[name="want"]:checked')].map((i) => i.value);
const source = () => (document.querySelector('input[name="source"]:checked') || {}).value;

async function targetTab() {
  const id = Number(new URLSearchParams(location.search).get("tab"));
  if (id) return chrome.tabs.get(id);
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function readPage() {
  try {
    const tab = await targetTab();
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: extractPart });
    return res && res.result ? res.result : { ecad: {} };
  } catch (e) {
    return { ecad: {}, error: String(e.message || e) };
  }
}

function showStatus(kind, html, { cancel = false } = {}) {
  const box = $("status");
  box.className = "notice " + (kind || "");
  $("status-text").innerHTML = html;
  $("cancel").hidden = !cancel;
  box.hidden = false;
}

const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function resultLines(r) {
  const rows = [];
  const add = (label, list) => { if (list && list.length) rows.push([label, [].concat(list).join(", ")]); };
  add("Symbol", r.symbols); add("Footprint", r.footprints); add("3D model", r.models); add("Datasheet", r.datasheet);
  add("Kept", r.kept);
  return rows;
}

function describeResult(last) {
  const r = last.reply || {};
  if (!r.ok) return ["error", "<strong>Couldn't add " + esc(last.mpn || "the part") + ".</strong><br>" + esc(r.error)];
  const rows = resultLines(r).map(([k, v]) => "<li><b>" + esc(k) + "</b>" + esc(v) + "</li>").join("");
  const notes = (r.notes || []).map((n) => "<div class='hint'>" + esc(n) + "</div>").join("");
  return ["ok", "<strong>Added " + esc(last.mpn || "part") + " to " + esc(last.library) + "</strong>" +
    (rows ? "<ul>" + rows + "</ul>" : "<br>Nothing new: it's already in the library.") + notes +
    (r.git ? "<div class='hint'>Git: " + esc(r.git) + "</div>" : "")];
}

function updateButton() {
  const w = wants();
  const zipNeeded = w.some((x) => x !== "datasheet");
  const recent = $("recent").value;
  $("source-set").style.opacity = zipNeeded ? "" : ".45";
  let label, hint = "";
  if (!w.length) { label = "Choose what to store"; }
  else if (!zipNeeded) { label = "Save datasheet"; }
  else if (recent) { label = "Import " + $("recent").selectedOptions[0].text; }
  else {
    const s = SOURCES[source()];
    label = "Get models from " + (s ? s.name : "…");
    hint = (page.ecad[source()] ? "Opens the part there" : "Searches the MPN there") +
      ": download the KiCad format and it imports itself.";
  }
  $("go").textContent = label;
  $("go").disabled = !w.length;
  $("go-hint").textContent = hint;
}

async function loadLibraries() {
  const reply = await native({ cmd: "hello" });
  if (!reply.ok) {
    $("helper").textContent = "not installed";
    $("helper").className = "pill err";
    if (reply.noHost) { $("setup").hidden = false; $("setup-detail").textContent = reply.error; }
    else showStatus("error", esc(reply.error));
    $("go").disabled = true;
    return;
  }
  $("helper").textContent = "ready";
  $("helper").className = "pill ok";
  $("helper").title = "Stockroom: " + reply.lib_dir;
  const push = $("push");
  if (reply.sync !== "remote") {
    push.checked = false;
    push.disabled = true;
    push.parentElement.title = "Your Stockroom has no sync repo. Rerun the kicad-setup installer to link it to your own private repo.";
  }
  if (reply.sync === "none") {
    $("commit").checked = false;
    $("commit").disabled = true;
    $("commit").parentElement.title = "Your Stockroom isn't a git repo (install git, then rerun the kicad-setup installer).";
  }
  const { prefs = {} } = await chrome.storage.local.get("prefs");
  const sel = $("library");
  sel.innerHTML = "";
  for (const lib of reply.libraries) {
    sel.add(new Option(lib.name + " (" + lib.parts + ")", lib.name));
  }
  sel.add(new Option("New library…", NEW_LIB));
  const names = reply.libraries.map((l) => l.name);
  sel.value = names.includes(prefs.library) ? prefs.library : reply.default;
}

async function loadRecent() {
  const items = await chrome.downloads.search({ orderBy: ["-startTime"], limit: 30, state: "complete" });
  const isZip = (d) => /\.zip$/i.test(d.filename) || /zip/i.test(d.mime || "");
  const zips = items.filter((d) => isZip(d) && d.exists !== false).slice(0, 8);
  for (const d of zips) {
    let name = d.filename.split(/[\\/]/).pop();
    if (!/\.zip$/i.test(name)) name = (d.finalUrl || d.url || "").split(/[?#]/)[0].split("/").pop() || name;
    $("recent").add(new Option(name, d.filename));
  }
  $("recent-box").hidden = !zips.length;
}

async function loadPrefs() {
  const { prefs = {} } = await chrome.storage.local.get("prefs");
  if (prefs.want) {
    for (const box of document.querySelectorAll('input[name="want"]')) box.checked = prefs.want.includes(box.value);
  }
  for (const k of ["commit", "push"]) if (k in prefs) $(k).checked = prefs[k];
  const found = Object.keys(page.ecad || {});
  const src = found[0] || prefs.source || "snapmagic";
  document.querySelector(`input[name="source"][value="${src}"]`).checked = true;
}

async function savePrefs() {
  const lib = $("library").value;
  await chrome.storage.local.set({
    prefs: { library: lib === NEW_LIB ? undefined : lib, want: wants(), source: source(),
             commit: $("commit").checked, push: $("push").checked },
  });
}

async function showState() {
  const { job, last } = await chrome.storage.local.get(["job", "last"]);
  if (job) {
    const where = job.zip ? "importing…" : "waiting for the zip from " + esc((SOURCES[job.source] || {}).name || "the model site") +
      ". Click its download button (KiCad format); the import starts when it finishes.";
    showStatus("", "<strong>" + esc(job.meta.mpn) + "</strong>: " + where, { cancel: true });
  } else if (last && !last.seen) {
    const [kind, html] = describeResult(last);
    showStatus(kind, html);
    await chrome.storage.local.set({ last: { ...last, seen: true } });
    send({ type: "seen" });
  }
}

async function createLibrary() {
  const name = $("new-lib-name").value.trim();
  if (!name || !$("new-lib-name").checkValidity()) { $("new-lib-name").reportValidity(); return; }
  $("new-lib-create").disabled = true;
  const reply = await native({ cmd: "new_library", name });
  $("new-lib-create").disabled = false;
  if (!reply.ok) { showStatus("error", esc(reply.error)); return; }
  await loadLibraries();
  $("library").value = name;
  $("new-lib").hidden = true;
  showStatus("ok", esc(reply.note));
}

async function submit(ev) {
  ev.preventDefault();
  if ($("library").value === NEW_LIB) { $("new-lib-name").focus(); return; }
  const mpn = $("mpn").value.trim();
  if (!mpn) { $("mpn").reportValidity(); return; }
  await savePrefs();
  const src = source();
  const q = encodeURIComponent(mpn);
  const job = {
    library: $("library").value, want: wants(), source: src,
    sourceUrl: page.ecad[src] || (SOURCES[src] ? SOURCES[src].search(q) : null),
    zip: $("recent").value || null,
    overwrite: $("overwrite").checked, commit: $("commit").checked, push: $("push").checked,
    meta: {
      mpn, manufacturer: $("manufacturer").value.trim(), description: page.description || "",
      distributor: $("distributor").value || null, distributor_pn: $("distributorPn").value.trim(),
      datasheet_url: $("datasheet").value.trim() || null,
    },
  };
  $("go").disabled = true;
  showStatus("", job.zip || !job.want.some((w) => w !== "datasheet") ? "Importing…" : "Opening " + esc(SOURCES[src].name) + "…");
  await send({ type: "start", job });
  setTimeout(() => { $("go").disabled = false; showState(); }, 400);
  if (!job.zip && job.want.some((w) => w !== "datasheet")) window.close();
}

async function init() {
  page = await readPage();
  $("mpn").value = page.mpn || "";
  $("manufacturer").value = page.manufacturer || "";
  $("distributor").value = page.distributor || "";
  $("distributorPn").value = page.distributorPn || "";
  $("datasheet").value = page.datasheet || "";
  for (const [k, url] of Object.entries(page.ecad || {})) {
    const em = document.querySelector(`em[data-for="${k}"]`);
    if (em && url) em.textContent = "on this page";
  }
  const bits = [];
  if (page.distributor) bits.push("Read from " + page.distributor + ".");
  else if (page.error) bits.push("Couldn't read this page; type the part in.");
  else bits.push("Not a DigiKey or Mouser product page? Type the part in.");
  if (page.mpn && !page.datasheet) bits.push("No datasheet link found.");
  $("found").textContent = bits.join(" ");

  await loadPrefs();
  await Promise.all([loadLibraries(), loadRecent(), showState()]);
  updateButton();
}

document.addEventListener("change", (e) => {
  if (e.target.id === "library") $("new-lib").hidden = e.target.value !== NEW_LIB;
  if (e.target.id === "push" && e.target.checked) $("commit").checked = true;
  if (e.target.id === "commit" && !e.target.checked) $("push").checked = false;
  updateButton();
});
$("form").addEventListener("submit", submit);
$("new-lib-create").addEventListener("click", createLibrary);
$("status-close").addEventListener("click", () => { $("status").hidden = true; });
$("cancel").addEventListener("click", async () => { await send({ type: "cancel" }); $("status").hidden = true; });
init();
