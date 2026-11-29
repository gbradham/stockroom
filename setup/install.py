"""Set up KiCad the kicad-setup way. Run it through install.ps1 / install.sh, or directly with any Python 3:

    python setup/install.py [--only STEP,...] [--skip STEP,...] [--uninstall] [--dry-run]

Steps (all by default):
    packages   pip-installs KiKit, Interactive HTML BOM and easyeda2kicad (for kpart) (versions in requirements.txt) into a private
               folder with KiCad's own Python. Nothing goes into KiCad's install, so no admin rights are
               needed and a KiCad update can't be broken by it.
    plugins    puts the kicad_setup_plugins action-plugin loader in KiCad's scripting/plugins folder, so the
               iBOM and KiKit buttons appear in the PCB editor's toolbar.
    templates  copies templates/* into KiCad's user template folder (File > New Project from Template).
    libraries  registers library/ (Personal symbols, footprints, 3D models) in KiCad's global library
               tables, through a ${KICAD_SETUP_LIB} path variable. KiCad must be closed for this step,
               and must have been opened once so its tables exist.
    commands   writes kfab, trace-calc, kpart, kikit and ibom launchers into a bin folder (see the end of the run).

Run it again any time (after a git pull, or after installing a new KiCad): every step is safe to repeat.
"""
import argparse
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
import kicadenv  # noqa: E402

STEPS = ("packages", "plugins", "templates", "libraries", "commands")
PLUGIN_PKG = "kicad_setup_plugins"
LIB_VAR = "KICAD_SETUP_LIB"
LIB_NAME = "Personal"
MARK = "kicad-setup"         # in descr of the lib-table rows we own, so uninstall finds them
TEMPLATES = os.path.join(REPO, "templates")
COMMANDS = {                 # name -> (python file in tools/, or "module:function" run through launch.py)
    "kfab": "kfab.py",
    "trace-calc": "trace_calc.py",
    "kpart": "kpart.py",
    "kikit": "kikit.ui:cli",
    "ibom": "InteractiveHtmlBom.generate_interactive_bom:main",
}


class Ctx(object):
    def __init__(self, kicad, dry):
        self.k = kicad
        self.dry = dry
        self.deps = kicadenv.deps_dir(kicad)
        self.bin = (os.path.join(kicadenv.setup_home(), "bin") if kicadenv.WIN
                    else os.path.join(os.path.expanduser("~"), ".local", "bin"))
        self.notes = []

    def say(self, msg):
        print(("  (dry run) " if self.dry else "  ") + msg)


def write(ctx, path, text, executable=False):
    ctx.say("write %s" % path)
    if ctx.dry:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\r\n" if path.endswith(".cmd") else "\n") as f:
        f.write(text)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ---------------------------------------------------------------- packages

def step_packages(ctx):
    py = ctx.k.python
    if not py:
        raise RuntimeError("no Python with KiCad's pcbnew module found; on Linux install KiCad's python3 "
                           "bindings (they come with the distro's kicad package)")
    pip = [py, "-m", "pip"]
    if subprocess.run(pip + ["--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        ctx.say("pip is missing from %s; trying ensurepip" % py)
        if not ctx.dry and subprocess.run([py, "-m", "ensurepip", "--user"]).returncode:
            raise RuntimeError("%s has no pip. On Debian/Ubuntu: sudo apt install python3-pip" % py)
    base = pip + ["install", "--upgrade", "--disable-pip-version-check", "--no-warn-script-location",
                  "--use-pep517", "--target", ctx.deps]
    if not kicadenv.WIN and not kicadenv.MAC:
        base.append("--break-system-packages")  # PEP 668: --target never touches the system's packages
    ctx.say("pip install requirements.txt, requirements-nodeps.txt -> %s" % ctx.deps)
    if ctx.dry:
        return
    os.makedirs(ctx.deps, exist_ok=True)
    for extra, req in (([], "requirements.txt"), (["--no-deps"], "requirements-nodeps.txt")):
        cmd = base + extra + ["-r", os.path.join(REPO, req)]
        r = subprocess.run(cmd)
        if r.returncode and "--break-system-packages" in cmd:
            cmd.remove("--break-system-packages")  # old pips don't know the flag
            r = subprocess.run(cmd)
        if r.returncode:
            raise RuntimeError("pip install -r %s failed (exit %d)" % (req, r.returncode))
    test = ("import sys; sys.path.append(%r); import os; os.environ['INTERACTIVE_HTML_BOM_CLI_MODE']='1'; "
            "import kikit, InteractiveHtmlBom, pcbnew; print('    KiKit', kikit.__version__)" % ctx.deps)
    r = subprocess.run([py, "-c", test])
    if r.returncode:
        ctx.notes.append("KiKit/iBOM installed but did not import with pcbnew; see the error above.")


def unstep_packages(ctx):
    if os.path.isdir(ctx.deps):
        ctx.say("remove %s" % ctx.deps)
        if not ctx.dry:
            shutil.rmtree(ctx.deps)


# ---------------------------------------------------------------- plugins

PLUGIN_INIT = '''"""Written by kicad-setup ({repo}). Loads the action plugins installed in kicad-setup's package
folder. Re-run kicad-setup's installer instead of editing this file; delete the folder to remove it."""
import os
import sys
import traceback

DEPS = {deps!r}

if os.path.isdir(DEPS) and DEPS not in sys.path:
    sys.path.append(DEPS)   # appended: KiCad's own packages keep priority

try:
    import InteractiveHtmlBom  # noqa: F401  (registers its action plugin on import)
except Exception:
    traceback.print_exc()

try:
    from kikit.actionPlugins import importAllPlugins
    importAllPlugins()
except Exception:
    traceback.print_exc()
'''


def step_plugins(ctx):
    target = os.path.join(ctx.k.plugins_dir, PLUGIN_PKG)
    write(ctx, os.path.join(target, "__init__.py"), PLUGIN_INIT.format(repo=REPO, deps=ctx.deps))
    pcm = os.path.join(ctx.k.data_dir, "3rdparty", "plugins")
    if os.path.isdir(pcm):
        dupes = [d for d in os.listdir(pcm) if re.search(r"(kikit|interactivehtmlbom|ibom)", d, re.I)]
        if dupes:
            ctx.notes.append("The Plugin and Content Manager also has %s installed; you'll see two buttons. "
                             "Uninstall it there (or delete %s) to keep one." % (", ".join(dupes), target))


def unstep_plugins(ctx):
    target = os.path.join(ctx.k.plugins_dir, PLUGIN_PKG)
    if os.path.isdir(target):
        ctx.say("remove %s" % target)
        if not ctx.dry:
            shutil.rmtree(target)


# ---------------------------------------------------------------- templates

def _templates():
    return sorted(d for d in os.listdir(TEMPLATES) if os.path.isdir(os.path.join(TEMPLATES, d)))


def step_templates(ctx):
    for name in _templates():
        dest = os.path.join(ctx.k.template_dir, name)
        ctx.say("template %s -> %s" % (name, dest))
        if not ctx.dry:
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            shutil.copytree(os.path.join(TEMPLATES, name), dest)


def unstep_templates(ctx):
    for name in _templates():
        dest = os.path.join(ctx.k.template_dir, name)
        if os.path.isdir(dest):
            ctx.say("remove %s" % dest)
            if not ctx.dry:
                shutil.rmtree(dest)


# ---------------------------------------------------------------- libraries

def kicad_running():
    names = ("kicad", "eeschema", "pcbnew")
    try:
        if kicadenv.WIN:
            out = subprocess.run(["tasklist"], stdout=subprocess.PIPE, universal_newlines=True).stdout.lower()
            return any(n + ".exe" in out for n in names)
        out = subprocess.run(["ps", "-A", "-o", "comm="], stdout=subprocess.PIPE, universal_newlines=True).stdout
        return any(os.path.basename(line.strip()).lower() in names for line in out.splitlines())
    except OSError:
        return False


def lib_row(name, uri, descr):
    return '  (lib (name "%s")(type "KiCad")(uri "%s")(options "")(descr "%s"))\n' % (name, uri, descr)


def set_table(ctx, path, row_name, row):
    """Add (or replace) our row in a global sym-lib-table / fp-lib-table, keeping a .bak of the original."""
    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    pattern = re.compile(r'^[ \t]*\(lib \(name "?%s"?\).*%s.*\)\s*\n' % (re.escape(row_name), MARK), re.M)
    new = pattern.sub("", text)   # drop our old row (a moved repo gets a fresh one)
    if row is not None:
        if re.search(r'\(name "?%s"?\)' % re.escape(row_name), new):
            ctx.notes.append("%s already has a library called %s that kicad-setup didn't add; left it alone."
                             % (path, row_name))
            return
        end = new.rstrip().rfind(")")
        new = new[:end].rstrip() + "\n" + row + ")\n"
    if new == text:
        ctx.say("unchanged %s" % path)
        return
    ctx.say("update %s" % path)
    if not ctx.dry:
        bak = path + ".kicad-setup.bak"
        if not os.path.exists(bak):
            shutil.copyfile(path, bak)
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)


def set_path_var(ctx, value):
    """Set (or with value None, remove) ${KICAD_SETUP_LIB} in kicad_common.json."""
    path = os.path.join(ctx.k.config_dir, "kicad_common.json")
    with io.open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    env = cfg.setdefault("environment", {})
    env_vars = env.get("vars") or {}
    if value is None:
        if LIB_VAR not in env_vars:
            return
        env_vars.pop(LIB_VAR)
    else:
        if env_vars.get(LIB_VAR) == value:
            ctx.say("unchanged ${%s} = %s" % (LIB_VAR, value))
            return
        env_vars[LIB_VAR] = value
    env["vars"] = env_vars or None
    ctx.say("%s ${%s} in %s" % ("remove" if value is None else "set", LIB_VAR, path))
    if not ctx.dry:
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")


def _lib_files(ctx):
    cfg = ctx.k.config_dir
    files = [os.path.join(cfg, n) for n in ("kicad_common.json", "sym-lib-table", "fp-lib-table")]
    missing = [f for f in files if not os.path.exists(f)]
    return files, missing


def step_libraries(ctx):
    files, missing = _lib_files(ctx)
    if missing:
        ctx.notes.append("Skipped libraries: %s doesn't exist yet. Open KiCad once (accept the default "
                         "libraries when it asks), close it, and run the installer again." % missing[0])
        return
    if kicad_running():
        raise RuntimeError("close KiCad first: it rewrites its library tables on exit (or --skip libraries)")
    lib = os.path.join(REPO, "library").replace("\\", "/")
    set_path_var(ctx, lib)
    descr = "Personal library from %s" % MARK
    set_table(ctx, files[1], LIB_NAME,
              lib_row(LIB_NAME, "${%s}/%s.kicad_sym" % (LIB_VAR, LIB_NAME), descr))
    set_table(ctx, files[2], LIB_NAME,
              lib_row(LIB_NAME, "${%s}/%s.pretty" % (LIB_VAR, LIB_NAME), descr))


def unstep_libraries(ctx):
    files, missing = _lib_files(ctx)
    if missing:
        return
    if kicad_running():
        raise RuntimeError("close KiCad first: it rewrites its library tables on exit")
    set_table(ctx, files[1], LIB_NAME, None)
    set_table(ctx, files[2], LIB_NAME, None)
    set_path_var(ctx, None)


# ---------------------------------------------------------------- commands

def _launcher(ctx, name, target):
    py = ctx.k.python or sys.executable
    tools = os.path.join(REPO, "tools")
    if target.endswith(".py"):
        args = [os.path.join(tools, target)]
    else:
        args = [os.path.join(tools, "launch.py"), ctx.deps, target]
    if kicadenv.WIN:
        body = ('@echo off\r\nset "KICAD_SETUP_DEPS=%s"\r\n"%s" %s %%*\r\n'
                % (ctx.deps, py, " ".join('"%s"' % a for a in args)))
        return os.path.join(ctx.bin, name + ".cmd"), body
    q = lambda s: "'" + s.replace("'", "'\\''") + "'"  # noqa: E731
    body = ("#!/bin/sh\n# written by kicad-setup (%s)\nexport KICAD_SETUP_DEPS=%s\nexec %s %s \"$@\"\n"
            % (REPO, q(ctx.deps), q(py), " ".join(q(a) for a in args)))
    return os.path.join(ctx.bin, name), body


def step_commands(ctx):
    for name, target in COMMANDS.items():
        path, body = _launcher(ctx, name, target)
        write(ctx, path, body, executable=True)
    on_path = [os.path.normcase(os.path.abspath(p)) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if os.path.normcase(os.path.abspath(ctx.bin)) not in on_path:
        if kicadenv.WIN:
            ctx.notes.append("Add %s to your PATH (install.ps1 does this for you), then open a new terminal."
                             % ctx.bin)
        else:
            ctx.notes.append('Add %s to your PATH: echo \'export PATH="$HOME/.local/bin:$PATH"\' >> ~/.profile'
                             % ctx.bin)


def unstep_commands(ctx):
    for name, target in COMMANDS.items():
        path, _ = _launcher(ctx, name, target)
        if os.path.exists(path):
            ctx.say("remove %s" % path)
            if not ctx.dry:
                os.remove(path)


# ---------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
    p.add_argument("--only", type=split, default=list(STEPS), help="comma-separated steps to run")
    p.add_argument("--skip", type=split, default=[], help="comma-separated steps to leave out")
    p.add_argument("--uninstall", action="store_true", help="undo the steps instead")
    p.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    a = p.parse_args(argv)
    bad = set(a.only + a.skip) - set(STEPS)
    if bad:
        p.error("unknown step(s): %s (steps: %s)" % (", ".join(sorted(bad)), ", ".join(STEPS)))
    steps = [s for s in STEPS if s in a.only and s not in a.skip]

    try:
        kicad = kicadenv.find()
    except RuntimeError as e:
        print("kicad-setup: %s" % e, file=sys.stderr)
        return 2
    ctx = Ctx(kicad, a.dry_run)
    print("kicad-setup: %r, Python %s" % (kicad, kicad.python or "(none with pcbnew)"))
    if kicad.major < 8:
        ctx.notes.append("KiCad %d is old: kfab needs 8+, and the template is in KiCad 10's format." % kicad.major)
    failed = []
    for s in (reversed(steps) if a.uninstall else steps):
        print("[%s%s]" % ("un-" if a.uninstall else "", s))
        try:
            globals()[("unstep_" if a.uninstall else "step_") + s](ctx)
        except (RuntimeError, OSError, ValueError) as e:
            print("  FAILED: %s" % e)
            failed.append(s)
    for n in ctx.notes:
        print("note: " + n)
    print("kicad-setup: %s%s" % ("uninstalled" if a.uninstall else "done",
                                  "; failed: " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
