#!/usr/bin/env python3
"""kfab: check a KiCad project and make everything a board house needs, in one command.

    kfab [PROJECT] [--fab pcbway|jlcpcb|generic] [-o OUT] [--check-only] [--skip STEP,...] [--allow-violations]

PROJECT is a folder holding one .kicad_pro, or a .kicad_pro / .kicad_pcb / .kicad_sch file (default: the
current folder). Outputs go to PROJECT/fab/ unless -o says otherwise:

    reports/erc.json, reports/drc.json   ERC and DRC (with schematic parity), summarised on screen
    gerbers/ + <name>_gerbers.zip        Gerbers and Excellon drill files, zipped for upload
    <name>_bom.csv                       BOM grouped by value and footprint, DNP parts left out, with
                                         MPN, Manufacturer, DigiKey and Mouser columns (LCSC for --fab jlcpcb)
    <name>_pos.csv                       pick-and-place, both sides, mm (JLCPCB column names with --fab jlcpcb)
    <name>_schematic.pdf, _board.pdf     for review
    <name>.step                          3D model for mechanical CAD (SOLIDWORKS, FreeCAD, Fusion)
    <name>_top.png, _bottom.png          renders (KiCad 9+)
    <name>_ibom.html                     Interactive HTML BOM, if InteractiveHtmlBom is installed

Steps you can --skip: erc, drc, gerbers, drill, bom, pos, pdf, step, render, ibom.

Exit code: 0 if ERC and DRC have no errors, 1 if they do (outputs are still made, so you can look),
2 if something could not run. --allow-violations always exits 0 after a successful run.

Needs KiCad 8 or newer (ERC/DRC from the command line arrived in 8). Plain Python 3.6+, no packages.
"""
import argparse
import collections
import csv
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kicadenv  # noqa: E402

STEPS = ("erc", "drc", "gerbers", "drill", "bom", "pos", "pdf", "step", "render", "ibom")
FABS = ("pcbway", "jlcpcb", "generic")
TECH_LAYERS = ["F.Paste", "B.Paste", "F.Silkscreen", "B.Silkscreen", "F.Mask", "B.Mask", "Edge.Cuts"]
BOM_FIELDS = {
    "pcbway": "Reference,Value,Footprint,${QUANTITY},MPN,Manufacturer,DigiKey,Mouser",
    "generic": "Reference,Value,Footprint,${QUANTITY},MPN,Manufacturer,DigiKey,Mouser",
    "jlcpcb": "Reference,Value,Footprint,${QUANTITY},MPN,Manufacturer,LCSC",
}
BOM_LABELS = {
    "pcbway": "Designator,Value,Package,Qty,Manufacturer Part Number,Manufacturer,DigiKey,Mouser",
    "generic": "Reference,Value,Footprint,Qty,MPN,Manufacturer,DigiKey,Mouser",
    "jlcpcb": "Designator,Comment,Footprint,Quantity,MPN,Manufacturer,LCSC Part #",
}
JLC_POS_HEADER = {"Ref": "Designator", "Val": "Val", "Package": "Package", "PosX": "Mid X", "PosY": "Mid Y",
                  "Rot": "Rotation", "Side": "Layer"}


class Failed(Exception):
    pass


# ---------------------------------------------------------------- project discovery

def find_project(path):
    """(name, folder, sch or None, pcb or None) for a folder or any of a project's files."""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        pros = glob.glob(os.path.join(path, "*.kicad_pro"))
        if len(pros) != 1:
            pcbs = glob.glob(os.path.join(path, "*.kicad_pcb"))
            if not pros and len(pcbs) == 1:
                pros = pcbs
            else:
                raise Failed("%s holds %d .kicad_pro files; name the one you mean" % (path, len(pros)))
        path = pros[0]
    folder, base = os.path.split(path)
    name = os.path.splitext(base)[0]
    sch = os.path.join(folder, name + ".kicad_sch")
    pcb = os.path.join(folder, name + ".kicad_pcb")
    sch, pcb = (p if os.path.exists(p) else None for p in (sch, pcb))
    if not sch and not pcb:
        raise Failed("no %s.kicad_sch or %s.kicad_pcb in %s" % (name, name, folder))
    return name, folder, sch, pcb


def copper_layers(pcb):
    """F.Cu, inner layers in order, B.Cu, read from the board file's layer table."""
    with io.open(pcb, encoding="utf-8") as f:
        head = f.read(20000)
    inner = sorted({int(n) for n in re.findall(r'\(\s*\d+\s+"In(\d+)\.Cu"', head)})
    return ["F.Cu"] + ["In%d.Cu" % n for n in inner] + ["B.Cu"]


# ---------------------------------------------------------------- reports

def count_report(path):
    """{section: Counter((severity, type))} for an ERC or DRC JSON report (ERC nests violations per sheet)."""
    with io.open(path, encoding="utf-8") as f:
        rep = json.load(f)
    out = collections.OrderedDict()
    items = list(rep.get("violations", []))
    for sheet in rep.get("sheets", []):
        items += sheet.get("violations", [])
    out["violations"] = collections.Counter((v.get("severity", "?"), v.get("type", "?")) for v in items)
    for section in ("unconnected_items", "schematic_parity"):
        if section in rep:
            out[section] = collections.Counter((v.get("severity", "?"), v.get("type", "?")) for v in rep[section])
    return out


def summarise(label, counts):
    errors = sum(n for c in counts.values() for (sev, _), n in c.items() if sev == "error")
    warnings = sum(n for c in counts.values() for (sev, _), n in c.items() if sev == "warning")
    print("  %-4s %s" % (label, "clean" if not errors and not warnings else
                         "%d error(s), %d warning(s)" % (errors, warnings)))
    for section, c in counts.items():
        for (sev, typ), n in sorted(c.items()):
            print("         %-8s %-30s x%-4d (%s)" % (sev, typ, n, section))
    return errors


# ---------------------------------------------------------------- output post-processing

def jlc_pos(path):
    """Rename KiCad's pick-and-place columns to JLCPCB's, and the Side values to Top/Bottom."""
    with io.open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if not rows:
        return
    side = rows[0].index("Side") if "Side" in rows[0] else None
    rows[0] = [JLC_POS_HEADER.get(h, h) for h in rows[0]]
    for r in rows[1:]:
        if side is not None and side < len(r):
            r[side] = {"top": "Top", "bottom": "Bottom"}.get(r[side].strip().lower(), r[side])
    with io.open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def zip_dir(src, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(src)):
            z.write(os.path.join(src, f), f)


# ---------------------------------------------------------------- the run

class Run(object):
    def __init__(self, kicad, verbose=False):
        self.k = kicad
        self.verbose = verbose
        self.warnings = []

    def cli(self, *args, **kw):
        """Run kicad-cli; soft=True turns a failure into a warning instead of stopping."""
        cmd = [self.k.cli] + list(args)
        if self.verbose:
            print("  $ " + " ".join(cmd))
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                           env=kw.get("env"))
        # kicad-cli exits 5 when --exit-code-violations finds some; we read the report instead
        if r.returncode != 0:
            msg = "%s failed (exit %d): %s" % (" ".join(args[:3]), r.returncode, r.stdout.strip()[-400:])
            if kw.get("soft"):
                self.warnings.append(msg)
                print("  skip %s" % msg.splitlines()[0])
                return None
            raise Failed(msg)
        return r

    def at_least(self, major):
        return self.k.major >= major


def ibom_command(kicad):
    """How to run InteractiveHtmlBom here: through kicad-setup's package folder, or an installed copy."""
    py = kicad.python or sys.executable
    deps = os.environ.get("KICAD_SETUP_DEPS") or kicadenv.deps_dir(kicad)
    if os.path.isdir(os.path.join(deps, "InteractiveHtmlBom")):
        return [py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "launch.py"), deps,
                "InteractiveHtmlBom.generate_interactive_bom:main"]
    exe = shutil.which("generate_interactive_bom")
    if exe:
        return [exe]
    r = subprocess.run([py, "-c", "import InteractiveHtmlBom"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env=dict(os.environ, INTERACTIVE_HTML_BOM_CLI_MODE="1"))
    if r.returncode == 0:
        return [py, "-m", "InteractiveHtmlBom.generate_interactive_bom"]
    return None


def build(args):
    kicad = kicadenv.find()
    if kicad.major < 8:
        raise Failed("%r: kfab needs KiCad 8 or newer" % kicad)
    name, folder, sch, pcb = find_project(args.project)
    out = os.path.abspath(args.output or os.path.join(folder, "fab"))
    reports = os.path.join(out, "reports")
    os.makedirs(reports, exist_ok=True)
    skip = set(args.skip)
    if args.check_only:
        skip |= set(STEPS) - {"erc", "drc"}
    run = Run(kicad, args.verbose)
    print("kfab: %s with %r, for %s -> %s" % (name, kicad, args.fab, out))

    errors = 0
    if sch and "erc" not in skip:
        rep = os.path.join(reports, "erc.json")
        run.cli("sch", "erc", "--severity-all", "--format", "json", "-o", rep, sch)
        errors += summarise("ERC", count_report(rep))
    if pcb and "drc" not in skip:
        rep = os.path.join(reports, "drc.json")
        cmd = ["pcb", "drc", "--severity-all", "--format", "json", "-o", rep]
        if sch:
            cmd.append("--schematic-parity")
        run.cli(*(cmd + [pcb]))
        errors += summarise("DRC", count_report(rep))

    made = []
    if pcb and "gerbers" not in skip:
        gerb = os.path.join(out, "gerbers")
        if os.path.isdir(gerb):
            shutil.rmtree(gerb)
        os.makedirs(gerb)
        layers = ",".join(copper_layers(pcb) + TECH_LAYERS)
        gerber_cmd = ["pcb", "export", "gerbers", "--layers", layers, "--subtract-soldermask", "-o", gerb + os.sep]
        if args.fab == "jlcpcb":
            gerber_cmd.insert(3, "--use-drill-file-origin")
        run.cli(*(gerber_cmd + [pcb]))
        if "drill" not in skip:
            run.cli("pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th",
                    "--generate-map", "--map-format", "gerberx2", "-o", gerb + os.sep, pcb)
        z = os.path.join(out, name + "_gerbers.zip")
        zip_dir(gerb, z)
        made.append(z)
    if sch and "bom" not in skip:
        bom = os.path.join(out, name + "_bom.csv")
        run.cli("sch", "export", "bom", "--fields", BOM_FIELDS[args.fab], "--labels", BOM_LABELS[args.fab],
                "--group-by", "Value,Footprint", "--ref-range-delimiter", "", "--exclude-dnp", "-o", bom, sch)
        made.append(bom)
    if pcb and "pos" not in skip:
        pos = os.path.join(out, name + "_pos.csv")
        cmd = ["pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both", "-o", pos]
        if run.at_least(9):
            cmd.insert(-2, "--exclude-dnp")
        if args.fab == "jlcpcb":
            cmd.insert(-2, "--use-drill-file-origin")   # same origin as its Gerbers
        run.cli(*(cmd + [pcb]))
        if args.fab == "jlcpcb":
            jlc_pos(pos)
        made.append(pos)
    if "pdf" not in skip:
        if sch:
            p = os.path.join(out, name + "_schematic.pdf")
            if run.cli("sch", "export", "pdf", "-o", p, sch, soft=True):
                made.append(p)
        if pcb:
            p = os.path.join(out, name + "_board.pdf")
            cmd = ["pcb", "export", "pdf", "--layers", "F.Cu,F.Silkscreen,F.Fab,Edge.Cuts", "-o", p]
            if run.at_least(9):
                cmd.insert(-2, "--mode-single")
            if run.cli(*(cmd + [pcb]), soft=True):
                made.append(p)
    if pcb and "step" not in skip:
        p = os.path.join(out, name + ".step")
        cmd = ["pcb", "export", "step", "--subst-models", "--force", "-o", p]
        if run.at_least(9):
            cmd[3:3] = ["--include-tracks", "--include-zones"]
        if run.cli(*(cmd + [pcb]), soft=True):
            made.append(p)
    if pcb and "render" not in skip and run.at_least(9):
        for side in ("top", "bottom"):
            p = os.path.join(out, "%s_%s.png" % (name, side))
            if run.cli("pcb", "render", "--side", side, "--width", "1600", "--height", "1200",
                       "--quality", "basic", "-o", p, pcb, soft=True):
                made.append(p)
    if pcb and "ibom" not in skip:
        cmd = ibom_command(kicad)
        if not cmd:
            print("  skip ibom: InteractiveHtmlBom is not installed (run the kicad-setup installer)")
        else:
            env = dict(os.environ, INTERACTIVE_HTML_BOM_CLI_MODE="1", INTERACTIVE_HTML_BOM_NO_DISPLAY="1")
            r = subprocess.run(cmd + ["--no-browser", "--dest-dir", out, "--name-format", "%f_ibom",
                                      "--include-tracks", "--include-nets", pcb],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, env=env)
            p = os.path.join(out, name + "_ibom.html")
            if r.returncode == 0 and os.path.exists(p):
                made.append(p)
            else:
                run.warnings.append("ibom failed: " + r.stdout.strip()[-400:])
                print("  skip ibom failed (exit %d): %s" % (r.returncode, r.stdout.strip()[-200:]))

    for p in made:
        print("  made %s" % os.path.relpath(p, out))
    if args.fab == "pcbway" and pcb and "gerbers" not in skip:
        print("  PCBWay: upload %s_gerbers.zip; for assembly also the _bom.csv and _pos.csv" % name)
    elif args.fab == "jlcpcb" and pcb and "gerbers" not in skip:
        print("  JLCPCB: upload %s_gerbers.zip; for assembly the _bom.csv (needs an LCSC field) and _pos.csv" % name)
    if errors:
        print("kfab: %d ERC/DRC error(s); see %s" % (errors, reports))
    return 1 if errors and not args.allow_violations else 0


def parse(argv):
    p = argparse.ArgumentParser(prog="kfab", description="Check a KiCad project and make its fab files.",
                                epilog="Steps: " + ", ".join(STEPS))
    p.add_argument("project", nargs="?", default=".", help="project folder or file (default: .)")
    p.add_argument("--fab", choices=FABS, default=os.environ.get("KFAB_FAB", "pcbway"),
                   help="board house the outputs are for (default: pcbway, or $KFAB_FAB)")
    p.add_argument("-o", "--output", help="output folder (default: <project>/fab)")
    p.add_argument("--check-only", action="store_true", help="only ERC and DRC")
    p.add_argument("--skip", default="", type=lambda s: [x.strip() for x in s.split(",") if x.strip()],
                   help="comma-separated steps to leave out")
    p.add_argument("--allow-violations", action="store_true", help="exit 0 even with ERC/DRC errors")
    p.add_argument("-v", "--verbose", action="store_true", help="print each kicad-cli command")
    a = p.parse_args(argv)
    bad = set(a.skip) - set(STEPS)
    if bad:
        p.error("unknown step(s) for --skip: %s" % ", ".join(sorted(bad)))
    return a


def main(argv=None):
    args = parse(sys.argv[1:] if argv is None else argv)
    try:
        return build(args)
    except (Failed, RuntimeError) as e:
        print("kfab: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
