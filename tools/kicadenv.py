"""Find KiCad and its per-user folders on Windows, macOS and Linux.

Set KICAD_ROOT to pick an install: the KiCad folder on Windows (C:/Program Files/KiCad/10.0),
KiCad.app on macOS, or the prefix that holds bin/kicad-cli on Linux (/usr, /usr/local, ...).

Runs on Python 3.6+ with no third-party packages, so any KiCad's bundled Python can run it.
"""
import glob
import os
import re
import shutil
import subprocess
import sys

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
SETUP_NAME = "kicad-setup"


def _version_key(path):
    m = re.search(r"(\d+)\.(\d+)", path)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _candidates():
    root = os.environ.get("KICAD_ROOT")
    if WIN:
        roots = [root] if root else sorted(
            glob.glob(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "KiCad", "*")),
            key=_version_key, reverse=True)
        for r in roots:
            yield os.path.join(r, "bin", "kicad-cli.exe"), os.path.join(r, "bin", "python.exe")
    elif MAC:
        apps = [root] if root else ["/Applications/KiCad/KiCad.app"] + sorted(
            glob.glob("/Applications/KiCad*/KiCad.app"), reverse=True)
        for a in apps:
            yield (os.path.join(a, "Contents", "MacOS", "kicad-cli"),
                   os.path.join(a, "Contents", "Frameworks", "Python.framework", "Versions", "Current",
                                "bin", "python3"))
    else:
        if root:
            yield os.path.join(root, "bin", "kicad-cli"), None
        found = shutil.which("kicad-cli")
        if found:
            yield found, None
        for p in ("/usr/bin/kicad-cli", "/usr/local/bin/kicad-cli"):
            yield p, None


def _linux_python():
    """The Python that has KiCad's pcbnew module (the system one for distro packages)."""
    for py in ("/usr/bin/python3", shutil.which("python3"), sys.executable):
        if py and os.path.exists(py):
            r = subprocess.run([py, "-c", "import pcbnew"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                return py
    return None


def cli_version(cli):
    r = subprocess.run([cli, "version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", r.stdout + r.stderr)
    if not m:
        raise RuntimeError("could not read the version from '%s version'" % cli)
    return tuple(int(x or 0) for x in m.groups())


def _documents():
    if WIN:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        # CSIDL_PERSONAL = 5: follows a Documents folder moved by OneDrive or a policy
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            return buf.value
        return os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(os.path.expanduser("~"), "Documents")


class KiCad(object):
    def __init__(self, cli, python, version):
        self.cli = cli
        self.python = python
        self.version = version
        self.major = version[0]
        series = "%d.0" % self.major
        home = os.path.expanduser("~")
        if WIN:
            self.config_dir = os.path.join(os.environ.get("APPDATA", home), "kicad", series)
            self.data_dir = os.path.join(_documents(), "KiCad", series)
        elif MAC:
            self.config_dir = os.path.join(home, "Library", "Preferences", "kicad", series)
            self.data_dir = os.path.join(_documents(), "KiCad", series)
        else:
            self.config_dir = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"),
                                           "kicad", series)
            self.data_dir = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"),
                                         "kicad", series)
        self.plugins_dir = os.path.join(self.data_dir, "scripting", "plugins")
        self.template_dir = os.path.join(self.data_dir, "template")

    def __repr__(self):
        return "KiCad %s (%s)" % (".".join(map(str, self.version)), self.cli)


def find():
    """The newest KiCad found, or raise RuntimeError."""
    for cli, py in _candidates():
        if cli and os.path.exists(cli):
            if not WIN and not MAC:
                py = _linux_python()
            elif py and not os.path.exists(py):
                py = None
            return KiCad(cli, py, cli_version(cli))
    raise RuntimeError("KiCad not found. Install KiCad 8 or newer, or set KICAD_ROOT to its folder.")


def setup_home():
    """Where kicad-setup keeps its Python packages and launchers (per user, no admin rights needed)."""
    if WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), SETUP_NAME)
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"),
                        SETUP_NAME)


LIBRARY_FOLDER = "Stockroom"          # in Documents
SYMBOLS, FOOTPRINTS, MODELS, DATASHEETS = "Symbols", "Footprints", "3D Models", "Datasheets"


def library_dir():
    """Your parts library, the Stockroom: Documents/Stockroom, or $KPART_LIB_DIR. KiCad finds it through the
    ${KICAD_SETUP_LIB} path variable the installer sets. Inside it:
        Symbols/<Library>.kicad_sym    Footprints/<Library>.pretty/    3D Models/    Datasheets/"""
    env = os.environ.get("KPART_LIB_DIR")
    if env:
        return os.path.abspath(os.path.expanduser(env))
    return os.path.join(_documents(), LIBRARY_FOLDER)


def deps_dir(kicad):
    """Packages (KiKit, iBOM) are installed here, one folder per KiCad major version and Python version."""
    tag = "kicad%d" % kicad.major
    if kicad.python:
        r = subprocess.run([kicad.python, "-c", "import sys; print('py%d%d' % sys.version_info[:2])"],
                           stdout=subprocess.PIPE, universal_newlines=True)
        tag += "-" + r.stdout.strip()
    return os.path.join(setup_home(), "deps", tag)


if __name__ == "__main__":
    k = find()
    print(k)
    for name in ("python", "config_dir", "data_dir", "plugins_dir", "template_dir"):
        print("  %-12s %s" % (name, getattr(k, name)))
    print("  %-12s %s" % ("deps", deps_dir(k)))
