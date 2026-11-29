// Reads a part off the product page the popup was opened on. Injected into the page by popup.js
// (chrome.scripting.executeScript), so it must be self-contained: no outer variables, no imports.
// Order: the page's structured data (JSON-LD / microdata), then labelled rows of the spec table, then
// site-specific elements. Everything it finds is shown in the popup for you to check and edit.
function extractPart() {
  const out = {
    url: location.href, site: location.hostname.replace(/^www\./, ""),
    mpn: "", manufacturer: "", description: "", distributor: "", distributorPn: "",
    datasheet: "", ecad: {},
  };
  const host = location.hostname;
  if (/digikey\./i.test(host)) out.distributor = "DigiKey";
  else if (/mouser\./i.test(host)) out.distributor = "Mouser";

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const first = (...vals) => vals.map(clean).find((v) => v) || "";

  // 1. JSON-LD Product
  const products = [];
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const data = JSON.parse(s.textContent);
      const stack = Array.isArray(data) ? [...data] : [data];
      while (stack.length) {
        const it = stack.shift();
        if (!it || typeof it !== "object") continue;
        if (Array.isArray(it["@graph"])) stack.push(...it["@graph"]);
        const type = [].concat(it["@type"] || []).join(" ");
        if (/Product/i.test(type)) products.push(it);
      }
    } catch (e) { /* not JSON */ }
  }
  const nameOf = (v) => (v && typeof v === "object" ? v.name : v) || "";
  for (const p of products) {
    out.mpn = first(out.mpn, p.mpn);
    out.manufacturer = first(out.manufacturer, nameOf(p.manufacturer), nameOf(p.brand));
    out.description = first(out.description, p.description);
    if (out.distributor) out.distributorPn = first(out.distributorPn, p.sku, p.productID);
  }

  // 2. microdata
  const prop = (name) => {
    const el = document.querySelector(`[itemprop="${name}"]`);
    return el ? clean(el.getAttribute("content") || el.textContent) : "";
  };
  out.mpn = first(out.mpn, prop("mpn"));
  out.manufacturer = first(out.manufacturer, prop("manufacturer"), prop("brand"));

  // 3. labelled rows ("Manufacturer Product Number  RP2040" in a table or a definition list)
  const labelled = (re) => {
    for (const el of document.querySelectorAll("th, td, dt, dd, span, div, label, strong, b")) {
      if (el.children.length > 2) continue;
      const t = clean(el.textContent);
      if (!t || t.length > 40 || !re.test(t)) continue;
      let next = el.nextElementSibling;
      if (!next && el.parentElement && el.parentElement.children.length === 2) {
        next = el.parentElement.lastElementChild === el ? null : el.parentElement.lastElementChild;
      }
      const v = next && clean(next.textContent);
      if (v && v.length < 80 && !re.test(v)) return v;
    }
    return "";
  };
  out.mpn = first(out.mpn, labelled(/^(Manufacturer (Product|Part) (Number|#)|Mfr\.? ?(Part )?(No\.?|#|Number))\s*:?$/i));
  out.manufacturer = first(out.manufacturer, labelled(/^(Manufacturer|Mfr\.?)\s*:?$/i));
  if (out.distributor === "DigiKey") out.distributorPn = first(out.distributorPn, labelled(/^(DigiKey|Digi-Key) (Product|Part) (Number|#)\s*:?$/i));
  if (out.distributor === "Mouser") out.distributorPn = first(out.distributorPn, labelled(/^Mouser (Part )?(No\.?|#|Number)\s*:?$/i));
  out.description = first(out.description, labelled(/^Description\s*:?$/i));

  // 4. site-specific elements
  const text = (sel) => { const el = document.querySelector(sel); return el ? clean(el.textContent) : ""; };
  out.mpn = first(out.mpn, text('[data-testid="mfr-number"]'), text("#spnManufacturerPartNumber"));
  out.manufacturer = first(out.manufacturer, text('[data-testid="overview-manufacturer"] a'), text("#lnkManufacturerName"));
  if (out.distributor === "DigiKey") out.distributorPn = first(out.distributorPn, text('[data-testid="product-number"]'));
  if (out.distributor === "Mouser") out.distributorPn = first(out.distributorPn, text("#spnMouserPartNumFormattedForProdInfo"));

  // datasheet and ECAD-model links
  const providers = {
    ultralibrarian: /ultralibrarian\.com/i,
    snapmagic: /snapeda\.com|snapmagic\.com/i,
    samacsys: /componentsearchengine\.com|samacsys/i,
  };
  const sheets = [];
  for (const a of document.querySelectorAll("a[href]")) {
    const href = a.href;
    if (!/^https?:/i.test(href)) continue;
    const label = clean([a.textContent, a.getAttribute("aria-label"), a.title, a.getAttribute("data-testid"), a.id].join(" "));
    if (/data ?sheet/i.test(label) || /datasheet/i.test(href)) sheets.push(href);
    for (const [name, re] of Object.entries(providers)) {
      if (re.test(href) && !out.ecad[name]) out.ecad[name] = href;
    }
  }
  out.datasheet = sheets.find((h) => /\.pdf(\?|#|$)/i.test(h)) || sheets[0] || "";
  return out;
}

if (typeof module !== "undefined") module.exports = { extractPart };
