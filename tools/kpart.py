#!/usr/bin/env python3
"""kpart: put a part's symbol, footprint, 3D model and datasheet into your Stockroom (your KiCad parts library).

    kpart ~/Downloads/ul_RP2040.zip                 import an Ultra Librarian / SnapMagic / SamacSys zip
    kpart part.zip --library Power                  into another library (see --list)
    kpart part.zip --mpn RP2040 --manufacturer "Raspberry Pi" --datasheet https://.../rp2040.pdf
    kpart part.zip --no-model --overwrite --commit  pick what to store; replace; git-commit (--push to sync)
    kpart --list                                    libraries and the parts in them
    kpart --new-library Power                       a new library, registered in KiCad
    kpart --datasheets                              download any datasheet this computer doesn't have
    kpart --init                                    create an empty Stockroom (the installer does this)

The "Add to Stockroom" Chrome button (browser/extension) drives the same code from a DigiKey or Mouser page.

The Stockroom is Documents/Stockroom (${STOCKROOM_LIB} in KiCad; $KPART_LIB_DIR or --lib-dir moves it):
    Symbols/<Library>.kicad_sym     the symbol, its Footprint field set to <Library>:<footprint>, plus MPN,
                                    Manufacturer, Datasheet and distributor part number fields
    Footprints/<Library>.pretty/    the footprint, its 3D model linked as ${STOCKROOM_LIB}/3D Models/<model>
    3D Models/                      STEP (preferred) and WRL models
    Datasheets/                     PDFs; the symbol also keeps the web link in "Datasheet URL", so
                                    `kpart --datasheets` can fetch any a computer is missing
If the Stockroom is a git repo (the installer can link it to your own private GitHub repo), --commit and
--push sync it to your other computers.

A part already in the library is kept unless you pass --overwrite, so your own fixes survive.
Pick the "KiCad 6 or newer" format when the download page asks; KiCad 5 symbols are converted when the
installed kicad-cli can do it.

Plain Python 3.6+, no packages. Uses kicad-cli (if found) to bring files up to your KiCad's format.
"""
import argparse
import glob
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kicadenv  # noqa: E402
import libtables  # noqa: E402

LIB_VAR = libtables.LIB_VAR
SYMBOLS, FOOTPRINTS, MODELS, DATASHEETS = kicadenv.SYMBOLS, kicadenv.FOOTPRINTS, kicadenv.MODELS, kicadenv.DATASHEETS
EMPTY_SYMBOL_LIB = ('(kicad_symbol_lib\n  (version 20231120)\n  (generator "kicad_symbol_editor")\n'
                    '  (generator_version "8.0")\n)\n')
DEFAULT_LIBRARY = "Personal"
PARTS = ("symbol", "footprint", "model", "datasheet")
MODEL_EXTS = (".step", ".stp", ".wrl")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.+-]{0,63}$")
UA = "Mozilla/5.0 (stockroom kpart)"


class Failed(Exception):
    pass


# ---------------------------------------------------------------- s-expression helpers

def _scan(text, depth_wanted, head):
    """[(start, end)] of every "(head ..." list at nesting depth `depth_wanted` (1 = the file's outer list)."""
    out = []
    depth, i, n, in_str, start = 0, 0, len(text), False, None
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
            if depth == depth_wanted and re.match(r"\(\s*%s[\s)]" % head, text[i:i + len(head) + 3]):
                start = i
        elif c == ")":
            if depth == depth_wanted and start is not None:
                out.append((start, i + 1))
                start = None
            depth -= 1
        i += 1
    return out


def top_level_symbols(text):
    """[(name, start, end)] for each (symbol "NAME" ...) directly inside (kicad_symbol_lib ...)."""
    out = []
    for s, e in _scan(text, 2, "symbol"):
        m = re.match(r'\(\s*symbol\s+"((?:[^"\\]|\\.)*)"', text[s:e])
        out.append((m.group(1) if m else "?", s, e))
    return out


def file_version(text):
    m = re.search(r"\(\s*version\s+(\d+)", text)
    return int(m.group(1)) if m else 0


def lib_header(text):
    syms = top_level_symbols(text)
    if not syms:
        return text
    return text[:syms[0][1]].rstrip() + "\n" + text[syms[-1][2]:].lstrip()


def q(value):
    return '"%s"' % value.replace("\\", "\\\\").replace('"', '\\"')


def properties(block):
    """[(name, start, end)] of the (property "name" ...) lists directly inside a symbol block."""
    out = []
    for s, e in _scan(block, 2, "property"):
        m = re.match(r'\(\s*property\s+"((?:[^"\\]|\\.)*)"', block[s:e])
        out.append((m.group(1) if m else "?", s, e))
    return out


def get_property(block, name):
    for n, s, e in properties(block):
        if n == name:
            m = re.match(r'\(\s*property\s+"(?:[^"\\]|\\.)*"\s+"((?:[^"\\]|\\.)*)"', block[s:e])
            return m.group(1) if m else ""
    return None


def set_property(block, name, value):
    """Set a symbol property, adding it (hidden, cloned from a hidden field such as Datasheet so it is in
    the file's own format) if the symbol doesn't have it."""
    props = properties(block)
    for n, s, e in props:
        if n == name:
            prop = re.sub(r'^(\(\s*property\s+"(?:[^"\\]|\\.)*"\s+)"(?:[^"\\]|\\.)*"',
                          lambda m: m.group(1) + q(value), block[s:e], count=1)
            return block[:s] + prop + block[e:]
    template = None
    for want in ("Datasheet", "Footprint", "Description", "ki_description"):
        template = next(((s, e) for n, s, e in props if n == want), None)
        if template:
            break
    if template is None:
        if not props:
            raise Failed("symbol has no properties to copy the format from")
        template = props[-1][1:]
    s, e = template
    prop = re.sub(r'^(\(\s*property\s+)"(?:[^"\\]|\\.)*"(\s+)"(?:[^"\\]|\\.)*"',
                  lambda m: m.group(1) + q(name) + m.group(2) + q(value), block[s:e], count=1)
    prop = re.sub(r"\(\s*id\s+\d+\s*\)", "", prop)          # KiCad 6 field ids must be unique; drop it
    if not re.search(r"\bhide\b", prop):                     # extra fields stay hidden on the schematic
        eff = _scan(prop, 2, "effects")
        if eff:
            end = eff[0][1] - 1
            prop = prop[:end] + " hide" + prop[end:]
    last_end = props[-1][2]
    indent = re.search(r"\n([ \t]*)\(\s*property", block)
    return block[:last_end] + "\n" + (indent.group(1) if indent else "    ") + prop + block[last_end:]


def symbol_name_for(mpn):
    """A part's symbol name: its MPN, minus the characters KiCad symbol names can't hold."""
    return re.sub(r'[:/\\"]+', "_", mpn.strip())[:96]


def rename_symbol(block, old, new):
    """Rename a symbol block: the symbol, its unit sub-symbols (<name>_<unit>_<style>), and a Value that was
    just the old name."""
    block = re.sub(r'^(\(\s*symbol\s+)"%s"' % re.escape(old), lambda m: m.group(1) + q(new), block, count=1)
    block = re.sub(r'(\(\s*symbol\s+)"%s_(\d+)_(\d+)"' % re.escape(old),
                   lambda m: m.group(1) + q("%s_%s_%s" % (new, m.group(2), m.group(3))), block)
    if get_property(block, "Value") == old:
        block = set_property(block, "Value", new)
    return block


def add_keywords(block, *words):
    """Make the symbol findable by these words in KiCad's symbol chooser (the ki_keywords field)."""
    have = (get_property(block, "ki_keywords") or "").split()
    extra = [w for word in words if word for w in word.split() if w not in have]
    return set_property(block, "ki_keywords", " ".join(have + extra)) if extra else block


def find_by_mpn(lib_text, mpn):
    """The name of a symbol in the library whose MPN field is `mpn`, or None."""
    if not mpn:
        return None
    for name, s, e in top_level_symbols(lib_text):
        if get_property(lib_text[s:e], "MPN") == mpn:
            return name
    return None


def remove_symbol(lib_text, name):
    """The library text without symbol `name` (and the indentation before it)."""
    for n, s, e in top_level_symbols(lib_text):
        if n == name:
            return re.sub(r"\n[ \t]*$", "", lib_text[:s]) + lib_text[e:]
    return lib_text


def merge_symbol(lib_text, name, block, overwrite):
    """Add (or with overwrite, replace) one symbol block. Returns (text, "added"|"replaced"|"kept")."""
    for n, s, e in top_level_symbols(lib_text):
        if n == name:
            if not overwrite:
                return lib_text, "kept"
            return lib_text[:s] + block + lib_text[e:], "replaced"
    end = lib_text.rstrip().rfind(")")
    return lib_text[:end].rstrip() + "\n  " + block + "\n)\n", "added"


# ---------------------------------------------------------------- libraries

def lib_dir_default():
    return kicadenv.library_dir()


def sym_path(lib_dir, library):
    return os.path.join(lib_dir, SYMBOLS, library + ".kicad_sym")


def pretty_path(lib_dir, library):
    return os.path.join(lib_dir, FOOTPRINTS, library + ".pretty")


def libraries(lib_dir):
    return sorted(os.path.basename(p)[:-len(".kicad_sym")]
                  for p in glob.glob(os.path.join(lib_dir, SYMBOLS, "*.kicad_sym")))


STOCKROOM_README = """# Stockroom

My KiCad parts library, filled by stockroom's *Add to Stockroom* button and `kpart`. KiCad reaches it
through the `${STOCKROOM_LIB}` path variable (Preferences > Configure Paths), which points at this folder.

| Folder | What | In KiCad |
|---|---|---|
| `Symbols/<Library>.kicad_sym` | symbols | the symbol library called <Library> |
| `Footprints/<Library>.pretty/` | footprints | the footprint library called <Library> |
| `3D Models/` | STEP / WRL models | `${STOCKROOM_LIB}/3D Models/<file>` in each footprint |
| `Datasheets/` | PDFs | `${STOCKROOM_LIB}/Datasheets/<file>.pdf` in each symbol (press D) |

Parts downloaded from Ultra Librarian, SnapMagic and SamacSys are licensed for your own use: keep this
folder, and any repo it syncs to, private.
"""


def init_library(lib_dir):
    """Create the Stockroom's folders and an empty Personal library where missing. Returns what was made."""
    made = []
    for d in (SYMBOLS, FOOTPRINTS, MODELS, DATASHEETS):
        path = os.path.join(lib_dir, d)
        if not os.path.isdir(path):
            os.makedirs(path)
            made.append(d + "/")
        if not os.listdir(path):
            open(os.path.join(path, ".gitkeep"), "a").close()
    if not libraries(lib_dir):
        write(sym_path(lib_dir, DEFAULT_LIBRARY), EMPTY_SYMBOL_LIB)
        os.makedirs(pretty_path(lib_dir, DEFAULT_LIBRARY), exist_ok=True)
        open(os.path.join(pretty_path(lib_dir, DEFAULT_LIBRARY), ".gitkeep"), "a").close()
        made.append(DEFAULT_LIBRARY + " library")
    if not os.path.exists(os.path.join(lib_dir, "README.md")):
        write(os.path.join(lib_dir, "README.md"), STOCKROOM_README)
    return made


def library_parts(lib_dir, library):
    path = sym_path(lib_dir, library)
    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    out = []
    for name, s, e in top_level_symbols(text):
        block = text[s:e]
        out.append({"name": name, "mpn": get_property(block, "MPN") or "",
                    "manufacturer": get_property(block, "Manufacturer") or "",
                    "footprint": get_property(block, "Footprint") or ""})
    return out


def create_library(lib_dir, name, register=True):
    """A new empty library (Symbols/<name>.kicad_sym + Footprints/<name>.pretty), registered in KiCad."""
    if not NAME_RE.match(name):
        raise Failed("library names are letters, digits, spaces, _ . + - (got %r)" % name)
    init_library(lib_dir)
    sym = sym_path(lib_dir, name)
    if os.path.exists(sym):
        raise Failed("there is already a %s library" % name)
    header = EMPTY_SYMBOL_LIB
    template = sym_path(lib_dir, DEFAULT_LIBRARY)
    if os.path.exists(template):
        with io.open(template, encoding="utf-8") as f:
            header = lib_header(f.read())
    write(sym, header)
    pretty = pretty_path(lib_dir, name)
    os.makedirs(pretty, exist_ok=True)
    open(os.path.join(pretty, ".gitkeep"), "a").close()
    note = "created %s" % name
    if register:
        note += "; " + register_library(name)
    return note


def register_library(name):
    try:
        k = kicadenv.find()
    except RuntimeError:
        return "KiCad not found, so not registered: rerun the installer once KiCad is installed"
    if not libtables.tables_exist(k.config_dir):
        return "not registered yet: open and close KiCad once, then rerun the installer"
    res = libtables.register(k.config_dir, name)
    if "foreign" in res.values():
        return "KiCad already has a library called %s that Stockroom didn't add; rename one of them" % name
    return "registered in KiCad (restart KiCad to see it)"


# ---------------------------------------------------------------- KiCad format upgrades

_kicad = []


def kicad_cli():
    if not _kicad:
        try:
            _kicad.append(kicadenv.find().cli)
        except RuntimeError:
            _kicad.append(None)
    return _kicad[0]


def cli_upgrade(kind, src, dest):
    """kicad-cli sym|fp upgrade src -o dest. True if it worked."""
    cli = kicad_cli()
    if not cli:
        return False
    r = subprocess.run([cli, kind, "upgrade", "--force", src, "-o", dest],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    return r.returncode == 0 and os.path.exists(dest)


# ---------------------------------------------------------------- reading a vendor zip

def safe_extract(zip_path, dest):
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/") or "__MACOSX" in name:
                continue
            target = os.path.join(dest, *name.split("/"))
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def find_files(root):
    found = {"sym": [], "legacy_sym": [], "fp": [], "legacy_fp": [], "model": []}
    for dirpath, _, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            low = f.lower()
            if low.endswith(".kicad_sym"):
                found["sym"].append(p)
            elif low.endswith(".lib"):
                with open(p, "rb") as fh:
                    if fh.read(32).startswith(b"EESchema-LIBRARY"):
                        found["legacy_sym"].append(p)
            elif low.endswith(".kicad_mod"):
                found["fp"].append(p)
            elif low.endswith(".mod"):
                found["legacy_fp"].append(p)
            elif low.endswith(MODEL_EXTS):
                found["model"].append(p)
    for v in found.values():
        v.sort()
    return found


def read(path):
    with io.open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def incoming_symbols(found, work):
    """The zip's symbols as one text in the installed KiCad's format, or None."""
    src = None
    if found["sym"]:
        src = max(found["sym"], key=lambda p: (file_version(read(p)), len(read(p))))
    elif found["legacy_sym"]:
        dest = os.path.join(work, "converted.kicad_sym")
        if not cli_upgrade("sym", found["legacy_sym"][0], dest):
            raise Failed("this zip only has a KiCad 5 symbol, which this KiCad can't convert. Download the "
                         "\"KiCad 6\" (or newer) format instead.")
        return read(dest)
    if src is None:
        return None
    dest = os.path.join(work, "upgraded.kicad_sym")
    return read(dest) if cli_upgrade("sym", src, dest) else read(src)


def incoming_footprints(found, work):
    """{name: text} of the zip's footprints."""
    out = {}
    for p in found["fp"]:
        name, text = os.path.splitext(os.path.basename(p))[0], read(p)
        # zips that carry KiCad 5 and 6+ copies of a footprint: keep the (footprint ...) one over (module ...)
        if name in out and re.match(r"\s*\(\s*footprint", out[name]) and not re.match(r"\s*\(\s*footprint", text):
            continue
        out[name] = text
    if not out and found["legacy_fp"]:
        for p in found["legacy_fp"]:
            dest = os.path.join(work, "converted.pretty")
            if cli_upgrade("fp", p, dest):
                for q_ in glob.glob(os.path.join(dest, "*.kicad_mod")):
                    out[os.path.splitext(os.path.basename(q_))[0]] = read(q_)
    return out


def model_clause(model_rel):
    return ('  (model %s\n    (offset (xyz 0 0 0))\n    (scale (xyz 1 1 1))\n    (rotate (xyz 0 0 0))\n  )\n'
            % q("${%s}/%s/%s" % (LIB_VAR, MODELS, model_rel)))


def relink_models(fp_text, models):
    """Point the footprint's 3D model(s) at ${STOCKROOM_LIB}/3D Models/. `models` maps a stem (lower case) to
    the file name stored there, STEP preferred. Adds a model line if the footprint has none."""
    def pick(path):
        stem = os.path.splitext(os.path.basename(path.replace("\\", "/")))[0].lower()
        if stem in models:
            return models[stem]
        return next(iter(models.values())) if len(models) == 1 else None

    found = [False]

    def repl(m):
        found[0] = True
        path = m.group(2) if m.group(2) is not None else m.group(3)
        name = pick(path)
        return m.group(1) + q("${%s}/%s/%s" % (LIB_VAR, MODELS, name)) if name else m.group(0)

    text = re.sub(r'(\(\s*model\s+)(?:"((?:[^"\\]|\\.)*)"|([^\s"()]+))', repl, fp_text)
    if not found[0] and models:
        end = text.rstrip().rfind(")")
        text = text[:end].rstrip() + "\n" + model_clause(sorted(models.values())[0]) + ")\n"
    return text


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._+-]+", "_", s).strip("_") or "part"


# ---------------------------------------------------------------- datasheets

def fetch(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/pdf,*/*"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest + ".part", "wb") as out:
        shutil.copyfileobj(r, out)
    with open(dest + ".part", "rb") as f:
        if not f.read(5).startswith(b"%PDF"):
            os.remove(dest + ".part")
            raise Failed("%s isn't a PDF (the site may need a browser; the Chrome extension can fetch it)" % url)
    os.replace(dest + ".part", dest)


def store_datasheet(lib_dir, stem, pdf=None, url=None):
    """Put a datasheet in Datasheets/<stem>.pdf from a local file or a URL. Returns the Datasheet field value."""
    d = os.path.join(lib_dir, DATASHEETS)
    os.makedirs(d, exist_ok=True)
    dest = os.path.join(d, safe_name(stem) + ".pdf")
    if pdf:
        with open(pdf, "rb") as f:
            if not f.read(5).startswith(b"%PDF"):
                raise Failed("%s isn't a PDF" % pdf)
        if os.path.abspath(pdf) != os.path.abspath(dest):
            shutil.copyfile(pdf, dest)
    elif url:
        fetch(url, dest)
    else:
        return None
    return "${%s}/%s/%s" % (LIB_VAR, DATASHEETS, os.path.basename(dest))


def local_datasheet(field, lib_dir):
    """The file a Datasheet field points at, if it's one of ours (or None); also reads older versions' forms."""
    for prefix in ("${%s}/%s/" % (LIB_VAR, DATASHEETS), "${%s}/datasheets/" % LIB_VAR,
                   "${KICAD_SETUP_LIB}/%s/" % DATASHEETS, "${KICAD_SETUP_LIB}/datasheets/", "${KICAD_SETUP_DATASHEETS}/"):
        if field.startswith(prefix):
            return os.path.join(lib_dir, DATASHEETS, field[len(prefix):])
    return None


def fetch_missing_datasheets(lib_dir):
    """For every symbol whose Datasheet is one of our local files that's missing on this computer, download
    it again from its "Datasheet URL"."""
    got, failed = [], []
    for lib in libraries(lib_dir):
        text = read(sym_path(lib_dir, lib))
        for name, s, e in top_level_symbols(text):
            block = text[s:e]
            url = get_property(block, "Datasheet URL") or ""
            dest = local_datasheet(get_property(block, "Datasheet") or "", lib_dir)
            if not dest or not url or os.path.exists(dest):
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            try:
                fetch(url, dest)
                got.append(name)
            except Exception as e:  # noqa: BLE001 (report and carry on)
                failed.append("%s (%s)" % (name, e))
    return got, failed


# ---------------------------------------------------------------- the import

def import_part(lib_dir, library=DEFAULT_LIBRARY, zip_path=None, want=PARTS, meta=None,
                datasheet_file=None, overwrite=False):
    """Import a vendor zip (and/or a datasheet) into `library`. meta: mpn, manufacturer, datasheet_url,
    distributor ("DigiKey"/"Mouser"), distributor_pn, description. Returns a report dict."""
    meta = dict(meta or {})
    want = set(want)
    lib_sym = sym_path(lib_dir, library)
    if not os.path.exists(lib_sym):
        raise Failed("no library called %s (have: %s)" % (library, ", ".join(libraries(lib_dir)) or "none yet"))
    pretty = pretty_path(lib_dir, library)
    models_dir = os.path.join(lib_dir, MODELS)
    rep = {"library": library, "symbols": [], "footprints": [], "models": [], "datasheet": None,
           "kept": [], "notes": []}

    work = tempfile.mkdtemp(prefix="kpart-")
    try:
        found = {"sym": [], "legacy_sym": [], "fp": [], "legacy_fp": [], "model": []}
        if zip_path:
            if not zipfile.is_zipfile(zip_path):
                raise Failed("%s isn't a zip file" % zip_path)
            safe_extract(zip_path, os.path.join(work, "zip"))
            found = find_files(os.path.join(work, "zip"))
            if not (found["sym"] or found["legacy_sym"] or found["fp"] or found["legacy_fp"] or found["model"]):
                raise Failed("no KiCad files in %s. On the download page, pick the KiCad format." %
                             os.path.basename(zip_path))

        # 3D models: STEP preferred; a clash with a different file of the same name gets the MPN prefixed
        models = {}
        if "model" in want and found["model"]:
            os.makedirs(models_dir, exist_ok=True)
            by_stem = {}
            for p in found["model"]:
                stem = os.path.splitext(os.path.basename(p))[0]
                by_stem.setdefault(stem, []).append(p)
            for stem, paths in sorted(by_stem.items()):
                paths.sort(key=lambda p: os.path.splitext(p)[1].lower() not in (".step", ".stp"))
                for p in paths:
                    name = os.path.basename(p)
                    dest = os.path.join(models_dir, name)
                    if os.path.exists(dest) and not overwrite:
                        with open(dest, "rb") as a, open(p, "rb") as b:
                            same = a.read() == b.read()
                        if not same:
                            name = safe_name(meta.get("mpn") or stem) + "_" + name
                            dest = os.path.join(models_dir, name)
                    if not os.path.exists(dest) or overwrite:
                        shutil.copyfile(p, dest)
                        rep["models"].append(name)
                    models.setdefault(stem.lower(), name)

        # footprints
        fp_names = []
        if "footprint" in want:
            fps = incoming_footprints(found, work)
            os.makedirs(pretty, exist_ok=True)
            for name, text in sorted(fps.items()):
                dest = os.path.join(pretty, name + ".kicad_mod")
                fp_names.append(name)
                if os.path.exists(dest) and not overwrite:
                    rep["kept"].append("footprint " + name)
                    continue
                text = re.sub(r'(\(\s*property\s+"LCSC Part")', '(property "LCSC"', text)
                write(dest, relink_models(text, models) if models else text)
                rep["footprints"].append(name)
        elif "model" in want and models:
            rep["notes"].append("models stored in 3D Models/ but not linked: no footprint was imported")

        # datasheet
        ds_field = None
        if "datasheet" in want and (datasheet_file or meta.get("datasheet_url")):
            stem = meta.get("mpn") or os.path.splitext(os.path.basename(datasheet_file or "datasheet"))[0]
            try:
                ds_field = store_datasheet(lib_dir, stem, datasheet_file,
                                           None if datasheet_file else meta.get("datasheet_url"))
                rep["datasheet"] = os.path.basename(ds_field)
            except Exception as e:  # noqa: BLE001
                rep["notes"].append("datasheet not saved: %s" % e)
                ds_field = None

        # symbol(s)
        lib_text = read(lib_sym)
        if "symbol" in want:
            incoming = incoming_symbols(found, work) if zip_path else None
            if incoming:
                if file_version(incoming) > file_version(lib_text):
                    up = os.path.join(work, "library.kicad_sym")
                    if cli_upgrade("sym", lib_sym, up):
                        lib_text = read(up)
                syms = top_level_symbols(incoming)
                for name, s, e in syms:
                    block = annotate(incoming[s:e], library, fp_names, meta, ds_field)
                    if meta.get("mpn") and len(syms) == 1:
                        # vendor zips name symbols all sorts of ways; name it after the part
                        new = symbol_name_for(meta["mpn"])
                        if new != name:
                            block = rename_symbol(block, name, new)
                            name = new
                    # the same part already here under another name (e.g. imported before parts were renamed)
                    same = find_by_mpn(lib_text, meta.get("mpn"))
                    if same and same != name:
                        if not overwrite:
                            rep["kept"].append("symbol " + same)
                            continue
                        lib_text = remove_symbol(lib_text, same)
                    lib_text, what = merge_symbol(lib_text, name, block, overwrite)
                    (rep["symbols"] if what != "kept" else rep["kept"]).append(
                        name if what != "kept" else "symbol " + name)
            elif zip_path:
                rep["notes"].append("no symbol in the zip")
        if ds_field and not rep["symbols"]:
            # datasheet for a part already in the library: attach it to the symbol with that MPN or name
            mpn = meta.get("mpn", "")
            for name, s, e in top_level_symbols(lib_text):
                block = lib_text[s:e]
                if mpn and (name == mpn or get_property(block, "MPN") == mpn):
                    block = set_property(block, "Datasheet", ds_field)
                    if meta.get("datasheet_url"):
                        block = set_property(block, "Datasheet URL", meta["datasheet_url"])
                    lib_text = lib_text[:s] + block + lib_text[e:]
                    rep["notes"].append("datasheet linked to %s" % name)
                    break
        if lib_text != read(lib_sym):
            write(lib_sym, lib_text)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return rep


def annotate(block, library, fp_names, meta, ds_field):
    """Point the symbol at its footprint in `library` and fill in the part's fields."""
    if fp_names:
        current = (get_property(block, "Footprint") or "").split(":")[-1]
        fp = current if current in fp_names else fp_names[0]
        block = set_property(block, "Footprint", "%s:%s" % (library, fp))
    block = re.sub(r'(\(\s*property\s+)"LCSC Part"', r'\1"LCSC"', block)
    fields = [("MPN", meta.get("mpn")), ("Manufacturer", meta.get("manufacturer"))]
    if meta.get("distributor") and meta.get("distributor_pn"):
        fields.append((meta["distributor"], meta["distributor_pn"]))
    if meta.get("description") and not (get_property(block, "Description") or "").strip():
        fields.append(("Description", meta["description"]))
    if ds_field:
        fields.append(("Datasheet", ds_field))
    if meta.get("datasheet_url"):
        fields.append(("Datasheet URL", meta["datasheet_url"]))
        if not ds_field and (get_property(block, "Datasheet") or "") in ("", "~"):
            fields.append(("Datasheet", meta["datasheet_url"]))
    for name, value in fields:
        if value:
            block = set_property(block, name, value)
    return add_keywords(block, meta.get("mpn"), meta.get("manufacturer"), meta.get("distributor_pn"))


def rename_to_mpn(lib_dir, library=None):
    """Rename symbols to their MPN field (and add it to their keywords), for parts imported with another
    name. Skips a symbol whose MPN name is already taken. Returns [(library, old, new)]."""
    done = []
    for lib in ([library] if library else libraries(lib_dir)):
        path = sym_path(lib_dir, lib)
        text = read(path)
        names = {n for n, _, _ in top_level_symbols(text)}
        for name, s, e in reversed(top_level_symbols(text)):
            block = text[s:e]
            mpn = get_property(block, "MPN") or ""
            new = symbol_name_for(mpn) if mpn else name
            if new != name and new not in names:
                block = rename_symbol(block, name, new)
                names.add(new)
                done.append((lib, name, new))
            block = add_keywords(block, mpn, get_property(block, "Manufacturer"))
            text = text[:s] + block + text[e:]
        if text != read(path):
            write(path, text)
    return done


# ---------------------------------------------------------------- git

def _git(lib_dir, *args):
    return subprocess.run(["git", "-C", lib_dir] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True)


def sync_status(lib_dir):
    """"none" (not a git repo), "local" (git, no remote) or "remote"."""
    if not os.path.isdir(os.path.join(lib_dir, ".git")):
        return "none"
    r = _git(lib_dir, "remote")
    return "remote" if r.returncode == 0 and r.stdout.strip() else "local"


def git(lib_dir, ids, push=False):
    """Commit the Stockroom (and push it, if asked and it has a sync repo)."""
    status = sync_status(lib_dir)
    if status == "none":
        return "the Stockroom isn't a git repo, so nothing was committed (rerun the installer to set up syncing)"
    _git(lib_dir, "add", "-A")
    if _git(lib_dir, "diff", "--cached", "--quiet").returncode == 0:
        return "nothing to commit"
    r = _git(lib_dir, "commit", "-q", "-m", "Add %s" % ", ".join(ids))
    if r.returncode:
        return "commit failed: " + r.stdout.strip()[-300:]
    if not push:
        return "committed" + (" (push to sync)" if status == "remote" else "")
    if status != "remote":
        return "committed; not pushed: the Stockroom has no sync repo (rerun the installer to add one)"
    r = _git(lib_dir, "push", "-q")
    return "committed and pushed" if r.returncode == 0 else "committed; push failed: " + r.stdout.strip()[-300:]


# ---------------------------------------------------------------- command line

def describe(rep):
    lines = []
    for kind in ("symbols", "footprints", "models"):
        if rep[kind]:
            lines.append("%-10s %s" % (kind, ", ".join(rep[kind])))
    if rep["datasheet"]:
        lines.append("%-10s %s" % ("datasheet", rep["datasheet"]))
    if rep["kept"]:
        lines.append("already in the library, kept (--overwrite replaces): " + ", ".join(rep["kept"]))
    lines += rep["notes"]
    return lines


def main(argv=None):
    p = argparse.ArgumentParser(prog="kpart", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n\n".join(__doc__.split("\n\n")[1:]))
    p.add_argument("zip", nargs="?", help="the KiCad zip from Ultra Librarian, SnapMagic or SamacSys")
    p.add_argument("--library", help="library to put it in (default: Personal)")
    p.add_argument("--mpn")
    p.add_argument("--manufacturer")
    p.add_argument("--description")
    p.add_argument("--datasheet", help="datasheet URL or local PDF")
    p.add_argument("--distributor", choices=("DigiKey", "Mouser"), help="adds a <distributor> part-number field")
    p.add_argument("--distributor-pn")
    for part in PARTS:
        p.add_argument("--no-" + part, action="store_true", help="don't store the " + part)
    p.add_argument("--overwrite", action="store_true", help="replace parts already in the library")
    p.add_argument("--commit", action="store_true", help="git-commit the library change")
    p.add_argument("--push", action="store_true", help="commit and push")
    p.add_argument("--list", action="store_true", help="list the libraries and their parts")
    p.add_argument("--new-library", metavar="NAME", help="create (and register in KiCad) a new library")
    p.add_argument("--datasheets", action="store_true", help="download datasheets missing on this computer")
    p.add_argument("--init", action="store_true", help="create the Stockroom's folders and an empty Personal library")
    p.add_argument("--rename-to-mpn", action="store_true",
                   help="name existing parts after their MPN, and make the MPN searchable (all libraries, or --library)")
    p.add_argument("--lib-dir", default=lib_dir_default(), help="the Stockroom folder (default: Documents/Stockroom)")
    a = p.parse_args(argv)
    lib_dir = os.path.abspath(a.lib_dir)
    try:
        if a.init:
            made = init_library(lib_dir)
            print("kpart: %s %s" % (lib_dir, "(created " + ", ".join(made) + ")" if made else "(already set up)"))
            return 0
        if not libraries(lib_dir):
            raise Failed("no Stockroom in %s yet: run the Stockroom installer (or kpart --init)" % lib_dir)
        if a.new_library:
            print("kpart: " + create_library(lib_dir, a.new_library))
            return 0
        if a.list:
            for lib in libraries(lib_dir):
                parts = library_parts(lib_dir, lib)
                print("%s (%d)" % (lib, len(parts)))
                for part in parts:
                    print("  %-32s %-24s %s" % (part["name"], part["mpn"], part["footprint"]))
            return 0
        if a.rename_to_mpn:
            done = rename_to_mpn(lib_dir, a.library)
            for lib, old, new in done:
                print("kpart: %s: %s -> %s" % (lib, old, new))
            print("kpart: renamed %d part(s); MPNs and manufacturers are now searchable in KiCad" % len(done))
            if done:
                print("kpart: schematics that already use a renamed part keep working; to relink one, change its "
                      "Library Link (Symbol Properties) to the new name")
            if done and (a.commit or a.push):
                print("kpart: " + git(lib_dir, ["renamed parts to their MPN"], a.push))
            return 0
        if a.datasheets:
            got, failed = fetch_missing_datasheets(lib_dir)
            print("kpart: downloaded %d datasheet(s)%s" % (len(got), ": " + ", ".join(got) if got else ""))
            for f in failed:
                print("kpart: failed: " + f)
            return 1 if failed else 0
        if not a.zip and not a.datasheet:
            p.error("give a zip to import (or --list, --new-library, --datasheets)")
        want = [part for part in PARTS if not getattr(a, "no_" + part)]
        ds = a.datasheet or ""
        is_url = bool(re.match(r"^https?://", ds))
        meta = {"mpn": a.mpn, "manufacturer": a.manufacturer, "description": a.description,
                "distributor": a.distributor, "distributor_pn": a.distributor_pn,
                "datasheet_url": ds if is_url else None}
        rep = import_part(lib_dir, a.library or DEFAULT_LIBRARY, a.zip, want, meta,
                          datasheet_file=None if is_url or not ds else ds, overwrite=a.overwrite)
        for line in describe(rep):
            print("kpart: " + line)
        if rep["symbols"] or rep["footprints"]:
            print("kpart: check pin 1, pads and pinout against the datasheet before ordering a board.")
        if a.commit or a.push:
            print("kpart: " + git(lib_dir, [a.mpn or os.path.basename(a.zip or "datasheet")], a.push))
        return 0
    except Failed as e:
        print("kpart: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
