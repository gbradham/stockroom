"""Edit KiCad's global library tables (sym-lib-table, fp-lib-table) and path variables (kicad_common.json).

Only rows whose description contains MARK are ever replaced or removed, so libraries you added yourself are
safe. The first edit of each file keeps a copy of the original next to it (<file>.stockroom.bak).
"""
import io
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kicadenv  # noqa: E402

MARK = "stockroom"
OURS = r"(?:stockroom|kicad-setup)"     # rows we made, including those from when this tool was "kicad-setup"
LIB_VAR = "STOCKROOM_LIB"


def lib_row(name, uri, descr):
    return '  (lib (name "%s")(type "KiCad")(uri "%s")(options "")(descr "%s"))\n' % (name, uri, descr)


def _backup(path):
    bak = path + ".stockroom.bak"
    if not os.path.exists(bak):
        shutil.copyfile(path, bak)


def set_row(path, name, row, dry=False):
    """Add or replace our row called `name` (row=None removes it). Returns "added", "unchanged",
    "removed", "foreign" (a library of that name that we didn't add exists; left alone)."""
    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    ours = re.compile(r'^[ \t]*\(lib \(name "?%s"?\).*%s.*\)[ \t]*\r?\n' % (re.escape(name), OURS), re.M)
    new = ours.sub("", text)
    if row is not None:
        if re.search(r'\(name "?%s"?\)' % re.escape(name), new):
            return "foreign"
        end = new.rstrip().rfind(")")
        new = new[:end].rstrip() + "\n" + row + ")\n"
    if new == text:
        return "unchanged"
    if not dry:
        _backup(path)
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
    return "removed" if row is None else "added"


def our_rows(path):
    """Names of the rows we added."""
    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    return re.findall(r'^[ \t]*\(lib \(name "?([^")]+)"?\).*%s' % OURS, text, re.M)


def set_path_var(config_dir, value, name=LIB_VAR, dry=False):
    """Set (or with value None, remove) a path variable in kicad_common.json. Returns True if changed."""
    path = os.path.join(config_dir, "kicad_common.json")
    with io.open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    env = cfg.setdefault("environment", {})
    env_vars = env.get("vars") or {}
    if value is None:
        if name not in env_vars:
            return False
        env_vars.pop(name)
    else:
        if env_vars.get(name) == value:
            return False
        env_vars[name] = value
    env["vars"] = env_vars or None
    if not dry:
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")
    return True


def register(config_dir, name, dry=False):
    """Register library `name` (Symbols/<name>.kicad_sym and Footprints/<name>.pretty under
    ${STOCKROOM_LIB}) in both global tables. Returns {table: result}."""
    descr = "%s library from %s" % (name, MARK)
    out = {}
    for table, uri in (("sym-lib-table", "${%s}/%s/%s.kicad_sym" % (LIB_VAR, kicadenv.SYMBOLS, name)),
                       ("fp-lib-table", "${%s}/%s/%s.pretty" % (LIB_VAR, kicadenv.FOOTPRINTS, name))):
        out[table] = set_row(os.path.join(config_dir, table), name, lib_row(name, uri, descr), dry)
    return out


def unregister(config_dir, name, dry=False):
    return {t: set_row(os.path.join(config_dir, t), name, None, dry) for t in ("sym-lib-table", "fp-lib-table")}


def tables_exist(config_dir):
    return all(os.path.exists(os.path.join(config_dir, n))
               for n in ("kicad_common.json", "sym-lib-table", "fp-lib-table"))
