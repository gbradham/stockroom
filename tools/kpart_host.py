#!/usr/bin/env python3
"""The local helper behind the "Add to Stockroom" Chrome extension (Chrome's native messaging).

Chrome starts it when the extension sends a message and talks JSON over stdin/stdout, each message prefixed
with its length (4 bytes, native byte order). Only the kicad-setup extension may start it: the installer
registers it with that extension's ID as the one allowed origin.

Requests ({"cmd": ...}) and replies ({"ok": true, ...} or {"ok": false, "error": "..."}):
    hello                                   -> version, Stockroom folder, sync (none/local/remote), libraries
    list         library                    -> parts in a library
    new_library  name                       -> creates and registers it
    import       zip?, datasheet_file?, library, want[], meta{}, overwrite, commit, push
                                            -> what was stored (kpart.import_part's report) and the git result

Logs to <kicad-setup home>/host.log. Plain Python 3.6+, no packages.
"""
import json
import os
import struct
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kicadenv  # noqa: E402
import kpart  # noqa: E402

VERSION = 1
NAME = "com.gbradham.kicad_setup"
MAX_MESSAGE = 1024 * 1024


def log(msg):
    try:
        os.makedirs(kicadenv.setup_home(), exist_ok=True)
        with open(os.path.join(kicadenv.setup_home(), "host.log"), "a", encoding="utf-8") as f:
            f.write(msg.rstrip() + "\n")
    except OSError:
        pass


def read_message(stream):
    raw = stream.read(4)
    if len(raw) < 4:
        return None
    n = struct.unpack("=I", raw)[0]
    if n > MAX_MESSAGE:
        raise ValueError("message too large")
    return json.loads(stream.read(n).decode("utf-8"))


def write_message(stream, obj):
    data = json.dumps(obj).encode("utf-8")
    stream.write(struct.pack("=I", len(data)))
    stream.write(data)
    stream.flush()


def _existing_file(path, label):
    if not path:
        return None
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise kpart.Failed("%s not found: %s" % (label, path))
    return path


def handle(msg, lib_dir):
    cmd = msg.get("cmd")
    if cmd == "hello":
        kpart.init_library(lib_dir)      # first use: create the Stockroom if the installer hasn't
        libs = [{"name": n, "parts": len(kpart.library_parts(lib_dir, n))} for n in kpart.libraries(lib_dir)]
        return {"version": VERSION, "lib_dir": lib_dir, "sync": kpart.sync_status(lib_dir),
                "libraries": libs, "default": kpart.DEFAULT_LIBRARY}
    if cmd == "list":
        return {"parts": kpart.library_parts(lib_dir, msg.get("library") or kpart.DEFAULT_LIBRARY)}
    if cmd == "new_library":
        note = kpart.create_library(lib_dir, (msg.get("name") or "").strip())
        return {"note": note, "libraries": kpart.libraries(lib_dir)}
    if cmd == "import":
        want = [w for w in msg.get("want") or kpart.PARTS if w in kpart.PARTS]
        meta = {k: (v or "").strip() if isinstance(v, str) else v
                for k, v in (msg.get("meta") or {}).items()}
        if meta.get("distributor") not in (None, "", "DigiKey", "Mouser"):
            meta["distributor"] = None
        zip_path = _existing_file(msg.get("zip"), "zip")
        ds_file = _existing_file(msg.get("datasheet_file"), "datasheet")
        if not zip_path and not ds_file and not meta.get("datasheet_url"):
            raise kpart.Failed("nothing to import")
        rep = kpart.import_part(lib_dir, msg.get("library") or kpart.DEFAULT_LIBRARY, zip_path, want, meta,
                                datasheet_file=ds_file, overwrite=bool(msg.get("overwrite")))
        rep["summary"] = kpart.describe(rep)
        if (msg.get("commit") or msg.get("push")) and (rep["symbols"] or rep["footprints"] or rep["models"]):
            rep["git"] = kpart.git(lib_dir, [meta.get("mpn") or os.path.basename(zip_path or "part")],
                                   bool(msg.get("push")))
        return rep
    raise kpart.Failed("unknown command %r" % cmd)


def main():
    # Anything that prints (git, a stray print) must not reach Chrome's stdout channel, so the real stdout is
    # kept for messages and fd 1 is pointed at stderr.
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    lib_dir = kpart.lib_dir_default()
    stdin = sys.stdin.buffer
    while True:
        try:
            msg = read_message(stdin)
        except Exception as e:  # noqa: BLE001
            log("bad message: %s" % e)
            return 1
        if msg is None:
            return 0
        log("<- %s" % json.dumps(msg)[:500])
        try:
            reply = dict(handle(msg, lib_dir), ok=True)
        except kpart.Failed as e:
            reply = {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            log(traceback.format_exc())
            reply = {"ok": False, "error": "%s: %s (details in %s)" % (
                type(e).__name__, e, os.path.join(kicadenv.setup_home(), "host.log"))}
        log("-> %s" % json.dumps(reply)[:500])
        write_message(out, reply)


if __name__ == "__main__":
    sys.exit(main())
