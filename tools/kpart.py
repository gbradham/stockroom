#!/usr/bin/env python3
"""kpart: add parts from LCSC / EasyEDA (over a million of them) to the Personal library, with symbol,
footprint and 3D model, in one command.

    kpart C2040                    RP2040: symbol, footprint and 3D model into library/
    kpart C2040 C14663 C25804      several at once
    kpart C2040 --overwrite        replace a part that's already in the library
    kpart C2040 --commit           and git-commit the library change
    kpart --list                   what's in the Personal library

Find the C-number on lcsc.com (or jlcpcb.com/parts): it's the "LCSC Part #" on each part's page.

What lands where (library/ is ${KICAD_SETUP_LIB}):
    Personal.kicad_sym             the symbol, with Footprint = Personal:<footprint>, and the LCSC,
                                   MPN, Manufacturer and Datasheet fields filled in (kfab's BOM uses them)
    Personal.pretty/<fp>.kicad_mod the footprint, its 3D model linked as ${KICAD_SETUP_LIB}/3d/<model>.step
    3d/<model>.step, .wrl          the 3D model (STEP for mechanical CAD and kfab's STEP export)

The conversion is done by easyeda2kicad (https://github.com/uPesy/easyeda2kicad.py). Community-drawn
EasyEDA parts vary in quality: check pin 1, pad sizes and the pinout against the datasheet before you
order a board with a new part.

Plain Python 3.9+; needs easyeda2kicad (installed by kicad-setup) and an internet connection.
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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kicadenv  # noqa: E402

LIB_NAME = "Personal"
LIB_VAR = "KICAD_SETUP_LIB"
DEFAULT_LIB = os.path.join(os.path.dirname(HERE), "library")
LCSC_RE = re.compile(r"^C\d+$")


class Failed(Exception):
    pass


# ---------------------------------------------------------------- s-expression helpers

def top_level_symbols(text):
    """[(name, start, end)] for each (symbol "NAME" ...) directly inside (kicad_symbol_lib ...)."""
    out = []
    depth, i, n, in_str = 0, 0, len(text), False
    start = None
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
            if depth == 2 and text.startswith("(symbol ", i):
                start = i
        elif c == ")":
            if depth == 2 and start is not None:
                m = re.match(r'\(symbol\s+"((?:[^"\\]|\\.)*)"', text[start:])
                out.append((m.group(1) if m else "?", start, i + 1))
                start = None
            depth -= 1
        i += 1
    return out


def lib_header(text):
    """The library file with its symbols taken out (version and generator kept)."""
    syms = top_level_symbols(text)
    if not syms:
        return text
    return text[:syms[0][1]].rstrip() + "\n" + text[syms[-1][2]:].lstrip()


def merge_symbols(lib_text, new_text, overwrite):
    """Add new_text's symbols to lib_text. Returns (text, added, skipped)."""
    have = {name: (s, e) for name, s, e in top_level_symbols(lib_text)}
    added, skipped = [], []
    for name, s, e in top_level_symbols(new_text):
        block = new_text[s:e]
        if name in have:
            if not overwrite:
                skipped.append(name)
                continue
            os_, oe = have[name]
            lib_text = lib_text[:os_] + block + lib_text[oe:]
            have = {n: (a, b) for n, a, b in top_level_symbols(lib_text)}
        else:
            end = lib_text.rstrip().rfind(")")
            lib_text = lib_text[:end].rstrip() + "\n  " + block + "\n)\n"
        added.append(name)
    return lib_text, added, skipped


def tidy_fields(text):
    """easyeda2kicad's "LCSC Part" field becomes "LCSC", the name kfab's BOM (and JLCPCB) use."""
    return re.sub(r'\(property(\s+)"LCSC Part"', r'(property\1"LCSC"', text)


def relink_model(fp_text, models_dir):
    """Point the footprint's 3D model at ${KICAD_SETUP_LIB}/3d/, preferring the STEP file."""
    def repl(m):
        base = os.path.splitext(os.path.basename(m.group(1).replace("\\", "/")))[0]
        ext = ".step" if os.path.exists(os.path.join(models_dir, base + ".step")) else ".wrl"
        return '(model "${%s}/3d/%s%s"' % (LIB_VAR, base, ext)
    return re.sub(r'\(model\s+"([^"]*)"', repl, fp_text)


# ---------------------------------------------------------------- the import

def easyeda2kicad_main():
    deps = os.environ.get("KICAD_SETUP_DEPS")
    if not deps:
        try:
            deps = kicadenv.deps_dir(kicadenv.find())
        except RuntimeError:
            deps = None
    if deps and os.path.isdir(deps) and deps not in sys.path:
        sys.path.insert(0, deps)
    try:
        from easyeda2kicad.__main__ import main
    except ImportError:
        raise Failed("easyeda2kicad is not installed: rerun the kicad-setup installer "
                     "(or pip install easyeda2kicad)")
    return main


def convert(ids, stage, lib_sym):
    """Run easyeda2kicad into a scratch folder whose symbol file has the library's own header, so the
    symbols come out in the library's file format."""
    out = os.path.join(stage, LIB_NAME)
    with io.open(lib_sym, encoding="utf-8") as f:
        header = lib_header(f.read())
    with io.open(out + ".kicad_sym", "w", encoding="utf-8", newline="\n") as f:
        f.write(header)
    main = easyeda2kicad_main()
    code = main(["--full", "--overwrite", "--output", out + ".kicad_sym", "--lcsc_id"] + list(ids))
    return out, code


def install_parts(stage_out, lib_dir, overwrite):
    """Merge a staged easyeda2kicad output into lib_dir. Returns a report dict."""
    rep = {"symbols": [], "footprints": [], "models": [], "skipped": []}
    models_dir = os.path.join(lib_dir, "3d")
    os.makedirs(models_dir, exist_ok=True)
    os.makedirs(os.path.join(lib_dir, LIB_NAME + ".pretty"), exist_ok=True)

    for src in sorted(glob.glob(os.path.join(stage_out + ".3dshapes", "*"))):
        dest = os.path.join(models_dir, os.path.basename(src))
        if os.path.exists(dest) and not overwrite:
            rep["skipped"].append("3d/" + os.path.basename(src))
            continue
        shutil.copyfile(src, dest)
        rep["models"].append(os.path.basename(src))

    for src in sorted(glob.glob(os.path.join(stage_out + ".pretty", "*.kicad_mod"))):
        dest = os.path.join(lib_dir, LIB_NAME + ".pretty", os.path.basename(src))
        if os.path.exists(dest) and not overwrite:
            rep["skipped"].append(LIB_NAME + ".pretty/" + os.path.basename(src))
            continue
        with io.open(src, encoding="utf-8") as f:
            text = relink_model(tidy_fields(f.read()), models_dir)
        with io.open(dest, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        rep["footprints"].append(os.path.basename(src)[:-len(".kicad_mod")])

    lib_sym = os.path.join(lib_dir, LIB_NAME + ".kicad_sym")
    with io.open(lib_sym, encoding="utf-8") as f:
        lib_text = f.read()
    with io.open(stage_out + ".kicad_sym", encoding="utf-8") as f:
        new_text = tidy_fields(f.read())
    merged, added, skipped = merge_symbols(lib_text, new_text, overwrite)
    if added:
        with io.open(lib_sym, "w", encoding="utf-8", newline="\n") as f:
            f.write(merged)
    rep["symbols"] = added
    rep["skipped"] += ["symbol " + s for s in skipped]
    return rep


def git_commit(lib_dir, ids, rep):
    repo = os.path.dirname(os.path.abspath(lib_dir))
    msg = "Add %s to the Personal library" % ", ".join(ids)
    body = "\n".join(["", "Symbols: " + ", ".join(rep["symbols"]) if rep["symbols"] else "",
                      "Footprints: " + ", ".join(rep["footprints"]) if rep["footprints"] else ""]).rstrip()
    subprocess.run(["git", "-C", repo, "add", os.path.relpath(lib_dir, repo)], check=True)
    r = subprocess.run(["git", "-C", repo, "commit", "-m", msg + ("\n" + body if body.strip() else "")])
    if r.returncode == 0:
        print("kpart: committed. Push with: git -C %s push" % repo)


def list_library(lib_dir):
    with io.open(os.path.join(lib_dir, LIB_NAME + ".kicad_sym"), encoding="utf-8") as f:
        text = f.read()
    syms = top_level_symbols(text)
    fps = sorted(os.path.basename(p)[:-10] for p in glob.glob(os.path.join(lib_dir, LIB_NAME + ".pretty",
                                                                          "*.kicad_mod")))
    print("%d symbol(s):" % len(syms))
    for name, s, e in syms:
        m = re.search(r'\(property\s+"LCSC"\s+"([^"]*)"', text[s:e])
        print("  %-40s %s" % (name, m.group(1) if m else ""))
    print("%d footprint(s):" % len(fps))
    for fp in fps:
        print("  " + fp)


def main(argv=None):
    p = argparse.ArgumentParser(prog="kpart", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n\n".join(__doc__.split("\n\n")[1:]))
    p.add_argument("ids", nargs="*", metavar="C-NUMBER", help="LCSC part numbers, e.g. C2040")
    p.add_argument("--overwrite", action="store_true", help="replace parts already in the library")
    p.add_argument("--commit", action="store_true", help="git-commit the library change")
    p.add_argument("--list", action="store_true", help="list the Personal library and exit")
    p.add_argument("--library", default=os.environ.get("KPART_LIBRARY", DEFAULT_LIB),
                   help="library folder (default: this repo's library/)")
    a = p.parse_args(argv)
    lib_dir = os.path.abspath(a.library)
    try:
        if not os.path.exists(os.path.join(lib_dir, LIB_NAME + ".kicad_sym")):
            raise Failed("no %s.kicad_sym in %s" % (LIB_NAME, lib_dir))
        if a.list:
            list_library(lib_dir)
            return 0
        if not a.ids:
            p.error("give at least one LCSC part number, e.g. kpart C2040")
        ids = [i.strip().upper() for i in a.ids]
        bad = [i for i in ids if not LCSC_RE.match(i)]
        if bad:
            raise Failed("not LCSC part numbers: %s (they look like C2040)" % ", ".join(bad))

        stage = tempfile.mkdtemp(prefix="kpart-")
        try:
            out, code = convert(ids, stage, os.path.join(lib_dir, LIB_NAME + ".kicad_sym"))
            if not os.path.exists(out + ".kicad_sym") or not glob.glob(os.path.join(out + ".pretty", "*")):
                raise Failed("easyeda2kicad made nothing (exit %s); check the part numbers and your "
                             "internet connection" % code)
            rep = install_parts(out, lib_dir, a.overwrite)
        finally:
            shutil.rmtree(stage, ignore_errors=True)

        print()
        for kind in ("symbols", "footprints", "models"):
            if rep[kind]:
                print("kpart: %-10s %s" % (kind, ", ".join(rep[kind])))
        if rep["skipped"]:
            print("kpart: already in the library, kept (use --overwrite to replace): " + ", ".join(rep["skipped"]))
        if code:
            print("kpart: easyeda2kicad reported a problem with some parts (exit %s); see above" % code)
        if not (rep["symbols"] or rep["footprints"] or rep["models"]):
            return 1 if code else 0
        print("kpart: in KiCad, the parts are in the %s library (reopen the symbol chooser to refresh)." % LIB_NAME)
        print("kpart: check pin 1, pads and pinout against the datasheet before ordering.")
        if a.commit:
            git_commit(lib_dir, ids, rep)
        else:
            print("kpart: commit them so your other computers get them: kpart ... --commit, or git commit")
        return 1 if code else 0
    except Failed as e:
        print("kpart: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
