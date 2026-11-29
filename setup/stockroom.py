"""Set up the Stockroom (your parts library, Documents/Stockroom) for the installer: create it, move in parts
from where earlier versions kept them, and optionally sync it with your own private git repo.

Sync is plain git: the Stockroom folder is a clone of the repo you give. A Stockroom without a repo is still
a local git repo, so the "Commit" option keeps a history.
"""
import glob
import io
import os
import re
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
import kicadenv  # noqa: E402
import kpart  # noqa: E402

OLD_REPO_LIBRARY = os.path.join(REPO, "library")
SKIP_MARK = "stockroom-sync-skipped"


class SyncError(Exception):
    pass


def git(cwd, *args, check=False):
    r = subprocess.run(["git"] + list(args), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    if check and r.returncode:
        raise SyncError("git %s failed: %s" % (" ".join(args[:2]), r.stdout.strip()[-400:]))
    return r


def have_git():
    return shutil.which("git") is not None


def has_parts(lib_dir):
    """True if the Stockroom holds anything beyond the empty starter files."""
    if not os.path.isdir(lib_dir):
        return False
    for lib in kpart.libraries(lib_dir):
        with io.open(kpart.sym_path(lib_dir, lib), encoding="utf-8") as f:
            if kpart.top_level_symbols(f.read()):
                return True
    for pattern in ("Footprints/*.pretty/*.kicad_mod", "3D Models/*", "Datasheets/*"):
        if [p for p in glob.glob(os.path.join(lib_dir, pattern)) if not p.endswith(".gitkeep")]:
            return True
    return False


def _ensure_identity(lib_dir):
    """Commits need a name and email; on a computer where git has none, give this repo a neutral one."""
    if not git(lib_dir, "config", "user.email").stdout.strip():
        git(lib_dir, "config", "user.email", "stockroom@localhost")
        git(lib_dir, "config", "user.name", "Stockroom")


def _commit_all(lib_dir, message):
    _ensure_identity(lib_dir)
    git(lib_dir, "add", "-A")
    if git(lib_dir, "diff", "--cached", "--quiet").returncode:
        git(lib_dir, "commit", "-q", "-m", message, check=True)


# ---------------------------------------------------------------- moving parts from earlier versions

def _rewrite_paths(text):
    """Paths written by earlier versions (when this tool was kicad-setup) in today's form."""
    text = text.replace("${KICAD_SETUP_LIB}/", "${STOCKROOM_LIB}/")
    text = text.replace("${STOCKROOM_LIB}/3d/", "${STOCKROOM_LIB}/%s/" % kicadenv.MODELS)
    text = text.replace("${KICAD_SETUP_DATASHEETS}/", "${STOCKROOM_LIB}/%s/" % kicadenv.DATASHEETS)
    return text.replace("${STOCKROOM_LIB}/datasheets/", "${STOCKROOM_LIB}/%s/" % kicadenv.DATASHEETS)


def upgrade_paths(lib_dir, say):
    """Rewrite older path variables inside the Stockroom's own symbol and footprint files."""
    changed = 0
    files = glob.glob(os.path.join(lib_dir, kicadenv.SYMBOLS, "*.kicad_sym")) + \
        glob.glob(os.path.join(lib_dir, kicadenv.FOOTPRINTS, "*.pretty", "*.kicad_mod"))
    for path in files:
        with io.open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        new = _rewrite_paths(text)
        if new != text:
            kpart.write(path, new)
            changed += 1
    if changed:
        say("updated the paths in %d Stockroom file(s) to ${STOCKROOM_LIB}" % changed)
    return changed


def _copy_tree_files(src_dir, dest_dir, rewrite=False):
    moved = []
    if not os.path.isdir(src_dir):
        return moved
    os.makedirs(dest_dir, exist_ok=True)
    for f in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, f)
        dest = os.path.join(dest_dir, f)
        if f == ".gitkeep" or os.path.isdir(src) or os.path.exists(dest):
            continue
        if rewrite:
            with io.open(src, encoding="utf-8", errors="replace") as fh:
                kpart.write(dest, _rewrite_paths(fh.read()))
        else:
            shutil.copyfile(src, dest)
        moved.append(f)
    return moved


def migrate(lib_dir, say):
    """Bring parts from the repo's old library/ folder and from Documents/Add to KiCad into the Stockroom.
    Copies (never deletes the originals) and never overwrites a file already in the Stockroom."""
    moved = []
    old = OLD_REPO_LIBRARY
    if os.path.isdir(old) and has_parts_old(old):
        for sym in glob.glob(os.path.join(old, "*.kicad_sym")):
            name = os.path.basename(sym)[:-len(".kicad_sym")]
            with io.open(sym, encoding="utf-8") as f:
                text = _rewrite_paths(f.read())
            target = kpart.sym_path(lib_dir, name)
            if not os.path.exists(target):
                kpart.write(target, text)
                moved.append("symbols " + name)
            else:
                with io.open(target, encoding="utf-8") as f:
                    lib_text = f.read()
                added = []
                for sname, s, e in kpart.top_level_symbols(text):
                    lib_text, what = kpart.merge_symbol(lib_text, sname, text[s:e], overwrite=False)
                    if what == "added":
                        added.append(sname)
                if added:
                    kpart.write(target, lib_text)
                    moved.append("symbols " + ", ".join(added))
        for pretty in glob.glob(os.path.join(old, "*.pretty")):
            got = _copy_tree_files(pretty, os.path.join(lib_dir, kicadenv.FOOTPRINTS, os.path.basename(pretty)),
                                   rewrite=True)
            if got:
                moved.append("footprints " + ", ".join(got))
        got = _copy_tree_files(os.path.join(old, "3d"), os.path.join(lib_dir, kicadenv.MODELS))
        if got:
            moved.append("3D models " + ", ".join(got))
        got = _copy_tree_files(os.path.join(old, "datasheets"), os.path.join(lib_dir, kicadenv.DATASHEETS))
        if got:
            moved.append("datasheets " + ", ".join(got))
    previous = os.path.join(os.path.dirname(lib_dir), "Add to KiCad", "Datasheets")
    got = _copy_tree_files(previous, os.path.join(lib_dir, kicadenv.DATASHEETS))
    if got:
        moved.append("datasheets from Add to KiCad: " + ", ".join(got))
    for d in (previous, os.path.dirname(previous)):      # the earlier version's folder, once it's empty
        try:
            os.rmdir(d)
        except OSError:
            pass
    for m in moved:
        say("moved into the Stockroom: " + m)
    return moved


def has_parts_old(old):
    for sym in glob.glob(os.path.join(old, "*.kicad_sym")):
        with io.open(sym, encoding="utf-8") as f:
            if kpart.top_level_symbols(f.read()):
                return True
    return bool(glob.glob(os.path.join(old, "*.pretty", "*.kicad_mod")) or
                [p for p in glob.glob(os.path.join(old, "3d", "*")) if not p.endswith(".gitkeep")])


# ---------------------------------------------------------------- sync

def remote_state(url):
    """"empty" (no commits yet), "full", or raise SyncError if git can't reach it."""
    r = git(None, "ls-remote", url)
    if r.returncode:
        raise SyncError("can't reach %s: %s\nCheck the URL, and that git on this computer can sign in to it "
                        "(for GitHub: GitHub Desktop, `gh auth login`, or an SSH key)." % (url, r.stdout.strip()[-300:]))
    return "full" if r.stdout.strip() else "empty"


def clone(url, lib_dir):
    """git clone, then make sure a branch with commits is checked out (a repo whose default branch is
    still empty while the Stockroom was pushed to another, e.g. main vs master)."""
    git(None, "clone", "-q", url, lib_dir, check=True)
    if git(lib_dir, "rev-parse", "--verify", "-q", "HEAD").returncode:
        branches = [b.strip() for b in git(lib_dir, "branch", "-r", "--format=%(refname:short)").stdout.split()
                    if b.strip() and not b.endswith("/HEAD")]
        if branches:
            pick = "origin/main" if "origin/main" in branches else branches[0]
            git(lib_dir, "checkout", "-q", "-B", pick.split("/", 1)[1], "--track", pick, check=True)


def current_remote(lib_dir):
    if not os.path.isdir(os.path.join(lib_dir, ".git")):
        return None
    r = git(lib_dir, "remote", "get-url", "origin")
    return r.stdout.strip() if r.returncode == 0 else None


def _set_aside(lib_dir):
    aside = "%s (before sync %s)" % (lib_dir, time.strftime("%Y-%m-%d %H%M%S"))
    os.rename(lib_dir, aside)
    return aside


def connect(lib_dir, url, say):
    """Make the Stockroom a clone of `url`, keeping anything already in it."""
    state = remote_state(url)
    exists = os.path.isdir(lib_dir) and os.listdir(lib_dir)
    if state == "full":
        if exists and has_parts(lib_dir):
            # both sides have parts: start from the repo, then add this computer's parts symbol by symbol
            # (git can't merge two symbol-library files); the old folder is kept as a backup
            aside = _set_aside(lib_dir)
            try:
                clone(url, lib_dir)
            except SyncError:
                shutil.rmtree(lib_dir, ignore_errors=True)
                os.rename(aside, lib_dir)                   # put this computer's Stockroom back as it was
                raise
            migrate_from(aside, lib_dir, say)
            say("this computer's parts were added to the synced Stockroom; the old folder is kept as %s "
                "(delete it once you've checked)" % aside)
            _commit_all(lib_dir, "Parts from this computer")
            git(lib_dir, "push", "-q")
            return
        if exists:
            aside = _set_aside(lib_dir)
            shutil.rmtree(aside, ignore_errors=True)        # only the empty starter files
        clone(url, lib_dir)
        say("cloned %s" % url)
        return
    # empty remote: this computer's Stockroom becomes its first commit
    os.makedirs(lib_dir, exist_ok=True)
    if not os.path.isdir(os.path.join(lib_dir, ".git")):
        git(lib_dir, "init", "-q", check=True)
    kpart.init_library(lib_dir)
    _commit_all(lib_dir, "Stockroom")
    if current_remote(lib_dir):
        git(lib_dir, "remote", "set-url", "origin", url, check=True)
    else:
        git(lib_dir, "remote", "add", "origin", url, check=True)
    git(lib_dir, "branch", "-M", "main")
    git(lib_dir, "push", "-q", "-u", "origin", "main", check=True)
    say("pushed the Stockroom to %s" % url)


def migrate_from(src, lib_dir, say):
    """Copy parts from a set-aside Stockroom into the fresh clone (keeps the clone's versions on clashes)."""
    for sym in glob.glob(os.path.join(src, kicadenv.SYMBOLS, "*.kicad_sym")):
        name = os.path.basename(sym)[:-len(".kicad_sym")]
        with io.open(sym, encoding="utf-8") as f:
            text = f.read()
        target = kpart.sym_path(lib_dir, name)
        if not os.path.exists(target):
            kpart.write(target, text)
            continue
        with io.open(target, encoding="utf-8") as f:
            lib_text = f.read()
        for sname, s, e in kpart.top_level_symbols(text):
            lib_text, _ = kpart.merge_symbol(lib_text, sname, text[s:e], overwrite=False)
        kpart.write(target, lib_text)
    for pretty in glob.glob(os.path.join(src, kicadenv.FOOTPRINTS, "*.pretty")):
        _copy_tree_files(pretty, os.path.join(lib_dir, kicadenv.FOOTPRINTS, os.path.basename(pretty)))
    for d in (kicadenv.MODELS, kicadenv.DATASHEETS):
        _copy_tree_files(os.path.join(src, d), os.path.join(lib_dir, d))
    say("copied this computer's parts into the synced Stockroom")


def ask_repo_url():
    """Ask once, on the terminal (even when the installer arrives through curl | sh). None if no terminal."""
    prompt = ("\nSync your parts library (Documents/Stockroom) with a git repo of your own, so your other computers\n"
              "get your parts? Create an empty PRIVATE repo named stockroom_<your username> (github.com/new),\n"
              "then paste its URL or <username>/stockroom_<username> here, or press Enter to skip: ")
    try:
        if os.name != "nt" and os.path.exists("/dev/tty"):
            with open("/dev/tty", "r+") as tty:
                tty.write(prompt)
                tty.flush()
                return tty.readline().strip()
        if sys.stdin and sys.stdin.isatty():
            return input(prompt).strip()
    except OSError:
        pass
    return None


def normalize_url(url):
    """"you/stockroom_you" (GitHub shorthand) -> https://github.com/you/stockroom_you.git; others unchanged."""
    url = (url or "").strip()
    if re.match(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", url):
        return "https://github.com/%s.git" % url
    return url


def setup(lib_dir, url, say, notes, interactive=True):
    """The whole Stockroom step. url: a repo URL, "none" to skip syncing, or None to ask (once)."""
    skip_mark = os.path.join(kicadenv.setup_home(), SKIP_MARK)
    remote = current_remote(lib_dir)
    if url is None and not remote and interactive and have_git() and not os.path.exists(skip_mark):
        url = ask_repo_url()
        if url == "":
            os.makedirs(kicadenv.setup_home(), exist_ok=True)
            open(skip_mark, "w").close()
            notes.append("Stockroom sync skipped; to add it later rerun the installer with "
                         "--library-repo <url of your private repo>.")
    url = normalize_url(url) if url else url
    if url and url.lower() != "none":
        if not have_git():
            raise SyncError("syncing needs git; install it and rerun")
        if remote and remote != url:
            git(lib_dir, "remote", "set-url", "origin", url, check=True)
            say("Stockroom now syncs with %s" % url)
        elif not remote:
            connect(lib_dir, url, say)
        if os.path.exists(skip_mark):
            os.remove(skip_mark)
    elif remote:
        r = git(lib_dir, "pull", "-q", "--ff-only")
        say("Stockroom synced with %s" % remote if r.returncode == 0 else
            "Stockroom: couldn't pull from %s (%s)" % (remote, r.stdout.strip()[-200:]))

    made = kpart.init_library(lib_dir)
    if made:
        say("created the Stockroom in %s (%s)" % (lib_dir, ", ".join(made)))
    moved = migrate(lib_dir, say)
    moved = upgrade_paths(lib_dir, say) or moved
    if have_git():
        if not os.path.isdir(os.path.join(lib_dir, ".git")):
            git(lib_dir, "init", "-q")
            git(lib_dir, "branch", "-M", "main")
        _commit_all(lib_dir, "Parts moved from an earlier stockroom" if moved else "Stockroom")
        if current_remote(lib_dir) and (moved or made):
            git(lib_dir, "push", "-q")
