"""Set up KiCad the Stockroom way. Run it through install.ps1 / install.sh, or directly with any Python 3:

    python setup/install.py [--only STEP,...] [--skip STEP,...] [--uninstall] [--dry-run]

Steps (all by default):
    packages   pip-installs KiKit and Interactive HTML BOM (versions in requirements.txt) into a private
               folder with KiCad's own Python. Nothing goes into KiCad's install, so no admin rights are
               needed and a KiCad update can't be broken by it.
    plugins    puts the stockroom_plugins action-plugin loader in KiCad's scripting/plugins folder, so the
               iBOM and KiKit buttons appear in the PCB editor's toolbar.
    templates  copies templates/* into KiCad's user template folder (File > New Project from Template).
    libraries  sets up your Stockroom (parts library) in Documents/Stockroom, offers once to sync it with your
               own private git repo (--library-repo URL), and registers its libraries in KiCad through the
               ${STOCKROOM_LIB} path variable. KiCad must be closed for this step, and must have been
               opened once so its tables exist.
    commands   writes kfab, trace-calc, kpart, kikit and ibom launchers into a bin folder (see the end of the run).
    browser    registers the helper the Stockroom Chrome extension talks to (Chrome, Edge, Brave, Arc,
               Chromium). Load the extension itself once: chrome://extensions > Developer mode >
               Load unpacked > browser/extension in this repo.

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
import libtables  # noqa: E402
import stockroom  # noqa: E402

STEPS = ("packages", "plugins", "templates", "libraries", "commands", "browser")
PLUGIN_PKG = "stockroom_plugins"
TEMPLATES = os.path.join(REPO, "templates")
COMMANDS = {                 # name -> (python file in tools/, or "module:function" run through launch.py)
    "kfab": "kfab.py",
    "trace-calc": "trace_calc.py",
    "kpart": "kpart.py",
    "kikit": "kikit.ui:cli",
    "ibom": "InteractiveHtmlBom.generate_interactive_bom:main",
}


class Ctx(object):
    def __init__(self, kicad, dry, library_repo=None, interactive=True):
        self.k = kicad
        self.library_repo = library_repo
        self.interactive = interactive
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

PLUGIN_INIT = '''"""Written by Stockroom ({repo}). Loads the action plugins installed in stockroom's package
folder. Re-run Stockroom's installer instead of editing this file; delete the folder to remove it."""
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


def step_libraries(ctx):
    lib = kicadenv.library_dir()
    if not ctx.dry:
        try:
            stockroom.setup(lib, ctx.library_repo, ctx.say, ctx.notes, interactive=ctx.interactive)
        except stockroom.SyncError as e:
            ctx.notes.append("Stockroom sync: %s" % e)
            stockroom.kpart.init_library(lib)
    cfg = ctx.k.config_dir
    if not libtables.tables_exist(cfg):
        ctx.notes.append("Your Stockroom is in %s, but KiCad's library tables don't exist yet in %s. Open KiCad "
                         "once (accept the default libraries when it asks), close it, and run the installer again "
                         "so KiCad can see it." % (lib, cfg))
        return
    if kicad_running():
        raise RuntimeError("close KiCad first: it rewrites its library tables on exit (or --skip libraries)")
    lib_var = lib.replace("\\", "/")
    changed = libtables.set_path_var(cfg, lib_var, dry=ctx.dry)
    ctx.say("%s ${%s} = %s" % ("set" if changed else "unchanged", libtables.LIB_VAR, lib_var))
    for old in ("KICAD_SETUP_LIB", "KICAD_SETUP_DATASHEETS"):      # from when this tool was kicad-setup
        if libtables.set_path_var(cfg, None, name=old, dry=ctx.dry):
            ctx.say("removed the old ${%s} path variable" % old)
    wanted = stockroom.kpart.libraries(lib)
    for name in wanted:
        res = libtables.register(cfg, name, dry=ctx.dry)
        if "foreign" in res.values():
            ctx.notes.append("KiCad already has a library called %s that Stockroom didn't add; left it alone."
                             % name)
        ctx.say("library %s: %s" % (name, ", ".join(sorted(set(res.values())))))
    # libraries we registered earlier whose files are gone (deleted or renamed)
    for name in sorted(set(libtables.our_rows(os.path.join(cfg, "sym-lib-table"))) - set(wanted)):
        libtables.unregister(cfg, name, dry=ctx.dry)
        ctx.say("library %s: removed (no longer in the Stockroom)" % name)


def unstep_libraries(ctx):
    cfg = ctx.k.config_dir
    if not libtables.tables_exist(cfg):
        return
    if kicad_running():
        raise RuntimeError("close KiCad first: it rewrites its library tables on exit")
    for table in ("sym-lib-table", "fp-lib-table"):
        for name in libtables.our_rows(os.path.join(cfg, table)):
            libtables.set_row(os.path.join(cfg, table), name, None, dry=ctx.dry)
            ctx.say("remove %s from %s" % (name, table))
    libtables.set_path_var(cfg, None, dry=ctx.dry)
    libtables.set_path_var(cfg, None, name="KICAD_SETUP_DATASHEETS", dry=ctx.dry)
    ctx.notes.append("Your Stockroom (%s) was left as it is; delete it yourself if you want it gone."
                     % kicadenv.library_dir())


# ---------------------------------------------------------------- commands

def _launcher(ctx, name, target):
    py = ctx.k.python or sys.executable
    tools = os.path.join(REPO, "tools")
    if target.endswith(".py"):
        args = [os.path.join(tools, target)]
    else:
        args = [os.path.join(tools, "launch.py"), ctx.deps, target]
    if kicadenv.WIN:
        body = ('@echo off\nset "STOCKROOM_DEPS=%s"\n"%s" %s %%*\n'
                % (ctx.deps, py, " ".join('"%s"' % a for a in args)))
        return os.path.join(ctx.bin, name + ".cmd"), body
    q = lambda s: "'" + s.replace("'", "'\\''") + "'"  # noqa: E731
    body = ("#!/bin/sh\n# written by stockroom (%s)\nexport STOCKROOM_DEPS=%s\nexec %s %s \"$@\"\n"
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


# ---------------------------------------------------------------- browser

HOST_NAME = "com.gbradham.stockroom"
EXTENSION_ID = "dmpchcbnimhpadhmeeondheidpgkcfeh"          # fixed by the "key" in browser/extension/manifest.json
EXTENSION_DIR = os.path.join(REPO, "browser", "extension")


def _browser_dirs():
    """NativeMessagingHosts folders of the Chromium browsers installed for this user (not on Windows,
    where the registry is used)."""
    home = os.path.expanduser("~")
    if kicadenv.MAC:
        base = os.path.join(home, "Library", "Application Support")
        browsers = ["Google/Chrome", "Google/Chrome Beta", "Google/Chrome Canary", "Chromium",
                    "BraveSoftware/Brave-Browser", "Microsoft Edge", "Arc/User Data", "Vivaldi"]
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        browsers = ["google-chrome", "google-chrome-beta", "chromium", "BraveSoftware/Brave-Browser",
                    "microsoft-edge", "vivaldi"]
    dirs = [os.path.join(base, b, "NativeMessagingHosts") for b in browsers
            if os.path.isdir(os.path.join(base, b))]
    chrome = os.path.join(base, browsers[0], "NativeMessagingHosts")
    return dirs or [chrome]          # Chrome's folder even if Chrome hasn't been started yet


_WIN_KEYS = [r"Software\Google\Chrome\NativeMessagingHosts", r"Software\Microsoft\Edge\NativeMessagingHosts",
             r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts", r"Software\Chromium\NativeMessagingHosts"]


def _host_paths(ctx):
    home = kicadenv.setup_home()
    launcher = os.path.join(home, "bin", "stockroom-host" + (".cmd" if kicadenv.WIN else ""))
    return launcher, os.path.join(home, "browser", HOST_NAME + ".json")


def step_browser(ctx):
    launcher, manifest = _host_paths(ctx)
    py = sys.executable if kicadenv.WIN and not ctx.k.python else (ctx.k.python or sys.executable)
    host = os.path.join(REPO, "tools", "kpart_host.py")
    if kicadenv.WIN:
        write(ctx, launcher, '@echo off\n"%s" -u "%s" %%*\n' % (py, host))   # write() makes the line ends CRLF
    else:
        write(ctx, launcher, "#!/bin/sh\n# written by stockroom: Chrome's helper for the Add to Stockroom button\n"
                             "exec '%s' -u '%s' \"$@\"\n" % (py.replace("'", "'\\''"), host.replace("'", "'\\''")),
              executable=True)
    text = json.dumps({"name": HOST_NAME, "description": "stockroom: Add to Stockroom",
                       "path": launcher, "type": "stdio",
                       "allowed_origins": ["chrome-extension://%s/" % EXTENSION_ID]}, indent=2) + "\n"
    write(ctx, manifest, text)
    if kicadenv.WIN:
        import winreg
        for key in _WIN_KEYS:
            ctx.say("registry HKCU\\%s\\%s" % (key, HOST_NAME))
            if not ctx.dry:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + "\\" + HOST_NAME) as k:
                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, manifest)
    else:
        for d in _browser_dirs():
            write(ctx, os.path.join(d, HOST_NAME + ".json"), text)
    ctx.notes.append("Chrome extension: open chrome://extensions, turn on Developer mode, click Load unpacked "
                     "and choose %s (once per browser; it then updates with git pull)." % EXTENSION_DIR)


def unstep_browser(ctx):
    launcher, manifest = _host_paths(ctx)
    paths = [launcher, manifest]
    if kicadenv.WIN:
        import winreg
        for key in _WIN_KEYS:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key + "\\" + HOST_NAME)
                ctx.say("removed registry HKCU\\%s\\%s" % (key, HOST_NAME))
            except OSError:
                pass
    else:
        paths += [os.path.join(d, HOST_NAME + ".json") for d in _browser_dirs()]
    for p in paths:
        if os.path.exists(p):
            ctx.say("remove %s" % p)
            if not ctx.dry:
                os.remove(p)


# ---------------------------------------------------------------- the old kicad-setup install

OLD_NAME, OLD_HOST, OLD_PLUGINS = "kicad-setup", "com.gbradham.kicad_setup", "kicad_setup_plugins"


def cleanup_old_install(ctx):
    """Remove what this tool installed when it was called kicad-setup. Its parts were moved into the
    Stockroom by the libraries step; the commands, template and plugins have been replaced by the steps."""
    removed = []
    old_home = os.path.join(os.path.dirname(kicadenv.setup_home()), OLD_NAME)
    for d in (os.path.join(ctx.k.plugins_dir, OLD_PLUGINS), old_home):
        if os.path.isdir(d):
            removed.append(d)
            if not ctx.dry:
                shutil.rmtree(d, ignore_errors=True)
    if kicadenv.WIN:
        import winreg
        for key in _WIN_KEYS:
            try:
                if not ctx.dry:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key + "\\" + OLD_HOST)
                removed.append("HKCU\\%s\\%s" % (key, OLD_HOST))
            except OSError:
                pass
    else:
        for d in _browser_dirs():
            p = os.path.join(d, OLD_HOST + ".json")
            if os.path.exists(p):
                removed.append(p)
                if not ctx.dry:
                    os.remove(p)
    for r in removed:
        ctx.say("removed the old kicad-setup %s" % r)
    old_clone = os.path.join(os.path.expanduser("~"), OLD_NAME)
    if os.path.isdir(old_clone) and os.path.abspath(old_clone) != os.path.abspath(REPO):
        ctx.notes.append("This tool is now Stockroom (%s). You can delete the old %s folder, and in "
                         "chrome://extensions remove the extension loaded from it, then Load unpacked %s."
                         % (REPO, old_clone, EXTENSION_DIR))


# ---------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
    p.add_argument("--only", type=split, default=list(STEPS), help="comma-separated steps to run")
    p.add_argument("--skip", type=split, default=[], help="comma-separated steps to leave out")
    p.add_argument("--uninstall", action="store_true", help="undo the steps instead")
    p.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    p.add_argument("--library-repo", default=os.environ.get("STOCKROOM_LIBRARY_REPO"), metavar="URL",
                   help="your own PRIVATE git repo to sync the Stockroom with ('none' to never ask)")
    p.add_argument("--no-input", action="store_true", help="don't ask anything (for scripts)")
    a = p.parse_args(argv)
    bad = set(a.only + a.skip) - set(STEPS)
    if bad:
        p.error("unknown step(s): %s (steps: %s)" % (", ".join(sorted(bad)), ", ".join(STEPS)))
    steps = [s for s in STEPS if s in a.only and s not in a.skip]

    try:
        kicad = kicadenv.find()
    except RuntimeError as e:
        print("stockroom: %s" % e, file=sys.stderr)
        return 2
    ctx = Ctx(kicad, a.dry_run, a.library_repo, interactive=not a.no_input)
    print("stockroom: %r, Python %s" % (kicad, kicad.python or "(none with pcbnew)"))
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
    if not a.uninstall:
        try:
            cleanup_old_install(ctx)
        except OSError as e:
            print("  couldn't fully remove the old kicad-setup install: %s" % e)
    for n in ctx.notes:
        print("note: " + n)
    print("stockroom: %s%s" % ("uninstalled" if a.uninstall else "done",
                                  "; failed: " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
