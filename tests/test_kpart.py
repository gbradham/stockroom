"""kpart: importing vendor zips into a library, datasheets, new libraries (no network, no KiCad needed)."""
import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "tests", "fixtures")]

import kpart  # noqa: E402
import vendor_zips  # noqa: E402

META = {"mpn": "RP2040", "manufacturer": "Raspberry Pi", "distributor": "DigiKey",
        "distributor_pn": "2648-RP2040TR13CT-ND", "datasheet_url": "https://example.com/rp2040.pdf"}


class KPart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lib = os.path.join(self.tmp, "library")
        kpart.init_library(self.lib)
        self.zips = vendor_zips.make(os.path.join(self.tmp, "zips"))
        self.pdf = os.path.join(self.tmp, "ds.pdf")
        with open(self.pdf, "wb") as f:
            f.write(b"%PDF-1.4 test\n")
        kpart._kicad[:] = [None]   # don't depend on an installed kicad-cli here
        self.ds_dir = os.path.join(self.lib, "Datasheets")

    def tearDown(self):
        kpart._kicad[:] = []
        shutil.rmtree(self.tmp)

    def read(self, *p):
        with io.open(os.path.join(self.lib, *p), encoding="utf-8") as f:
            return f.read()

    def imp(self, vendor, **kw):
        args = dict(meta=META, datasheet_file=self.pdf)
        args.update(kw)
        return kpart.import_part(self.lib, kw.pop("library", "Personal"), self.zips[vendor],
                                 **{k: v for k, v in args.items() if k != "library"})

    def check_imported(self, model):
        sym = self.read("Symbols", "Personal.kicad_sym")
        syms = kpart.top_level_symbols(sym)
        self.assertEqual([n for n, _, _ in syms], ["RP2040"])
        block = sym[syms[0][1]:syms[0][2]]
        self.assertEqual(kpart.get_property(block, "Footprint"), "Personal:QFN50P700X700X90-57N")
        self.assertEqual(kpart.get_property(block, "MPN"), "RP2040")
        self.assertEqual(kpart.get_property(block, "Manufacturer"), "Raspberry Pi")
        self.assertEqual(kpart.get_property(block, "DigiKey"), "2648-RP2040TR13CT-ND")
        self.assertEqual(kpart.get_property(block, "Datasheet"), "${KICAD_SETUP_LIB}/Datasheets/RP2040.pdf")
        self.assertEqual(kpart.get_property(block, "Datasheet URL"), "https://example.com/rp2040.pdf")
        self.assertTrue(sym.startswith("(kicad_symbol_lib") and sym.rstrip().endswith(")"))
        fp = self.read("Footprints", "Personal.pretty", "QFN50P700X700X90-57N.kicad_mod")
        self.assertIn('(model "${KICAD_SETUP_LIB}/3D Models/%s"' % model, fp)
        self.assertEqual(fp.count("(model"), 1)
        self.assertTrue(os.path.exists(os.path.join(self.lib, "3D Models", model)))
        self.assertTrue(os.path.exists(os.path.join(self.ds_dir, "RP2040.pdf")))

    def test_snapmagic(self):
        rep = self.imp("snapmagic")
        self.assertEqual(rep["symbols"], ["RP2040"])
        self.check_imported("RP2040.step")

    def test_ultralibrarian_prefers_kicad6_footprint_and_adds_model(self):
        self.imp("ultralibrarian")
        self.check_imported("RP2040.step")
        self.assertIn("(footprint", self.read("Footprints", "Personal.pretty", "QFN50P700X700X90-57N.kicad_mod"))

    def test_samacsys(self):
        self.imp("samacsys")
        self.check_imported("RP2040.stp")

    def test_new_fields_are_hidden_and_in_the_file_format(self):
        self.imp("snapmagic")
        block = self.read("Symbols", "Personal.kicad_sym")
        for name, s, e in kpart.properties(block[block.index('(symbol "RP2040"'):]):
            if name in ("MPN", "DigiKey", "Datasheet URL"):
                prop = block[block.index('(symbol "RP2040"'):][s:e]
                self.assertIn("hide", prop)
                self.assertNotIn("(id ", prop)

    def test_choose_what_to_store(self):
        rep = self.imp("snapmagic", want=("symbol", "datasheet"))
        self.assertEqual(rep["footprints"], [])
        self.assertEqual(rep["models"], [])
        self.assertFalse(os.listdir(os.path.join(self.lib, "Footprints", "Personal.pretty")) != [".gitkeep"])
        self.assertIn('"RP2040"', self.read("Symbols", "Personal.kicad_sym"))

    def test_existing_part_kept_unless_overwrite(self):
        self.imp("snapmagic")
        path = os.path.join(self.lib, "Symbols", "Personal.kicad_sym")
        text = self.read("Symbols", "Personal.kicad_sym").replace('"Raspberry Pi"', '"EDITED"')
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(text)
        rep = self.imp("samacsys")
        self.assertIn("symbol RP2040", rep["kept"])
        self.assertIn('"EDITED"', self.read("Symbols", "Personal.kicad_sym"))
        self.imp("samacsys", overwrite=True)
        self.assertNotIn('"EDITED"', self.read("Symbols", "Personal.kicad_sym"))
        self.assertEqual(len(kpart.top_level_symbols(self.read("Symbols", "Personal.kicad_sym"))), 1)

    def test_model_name_clash_keeps_both(self):
        self.imp("snapmagic")
        os.makedirs(os.path.join(self.tmp, "z2"))
        other = os.path.join(self.tmp, "z2", "other.zip")
        with zipfile.ZipFile(self.zips["snapmagic"]) as src, zipfile.ZipFile(other, "w") as dst:
            for n in src.namelist():
                data = src.read(n)
                dst.writestr(n, data + b"\n/* different */" if n.endswith(".step") else data)
        meta = dict(META, mpn="RP2040B")
        rep = kpart.import_part(self.lib, "Personal", other, meta=meta)
        self.assertIn("RP2040B_RP2040.step", rep["models"])

    def test_new_library(self):
        kpart.create_library(self.lib, "Power", register=False)
        self.assertIn("Power", kpart.libraries(self.lib))
        self.imp("samacsys", library="Power")
        self.assertIn('"Power:QFN50P700X700X90-57N"', self.read("Symbols", "Power.kicad_sym"))
        self.assertTrue(os.path.isdir(os.path.join(self.lib, "Footprints", "Power.pretty")))
        with self.assertRaises(kpart.Failed):
            kpart.create_library(self.lib, "Power", register=False)
        with self.assertRaises(kpart.Failed):
            kpart.create_library(self.lib, "../evil", register=False)

    def test_datasheet_only_links_existing_part(self):
        self.imp("snapmagic", want=("symbol",))
        other = os.path.join(self.tmp, "other.pdf")
        with open(other, "wb") as f:
            f.write(b"%PDF-1.7 new\n")
        rep = kpart.import_part(self.lib, "Personal", None, want=("datasheet",), meta=META, datasheet_file=other)
        self.assertEqual(rep["datasheet"], "RP2040.pdf")
        self.assertIn("${KICAD_SETUP_LIB}/Datasheets/RP2040.pdf", self.read("Symbols", "Personal.kicad_sym"))

    def test_local_datasheet_paths(self):
        ds = os.path.join(self.lib, "Datasheets")
        self.assertEqual(kpart.local_datasheet("${KICAD_SETUP_LIB}/Datasheets/X.pdf", self.lib), os.path.join(ds, "X.pdf"))
        self.assertEqual(kpart.local_datasheet("${KICAD_SETUP_DATASHEETS}/Y.pdf", self.lib), os.path.join(ds, "Y.pdf"))
        self.assertEqual(kpart.local_datasheet("${KICAD_SETUP_LIB}/datasheets/Z.pdf", self.lib), os.path.join(ds, "Z.pdf"))
        self.assertIsNone(kpart.local_datasheet("https://example.com/x.pdf", self.lib))

    def test_default_stockroom_folder(self):
        import kicadenv
        old = os.environ.pop("KPART_LIB_DIR", None)
        try:
            self.assertTrue(kicadenv.library_dir().endswith(os.path.join("Documents", "Stockroom")))
        finally:
            if old is not None:
                os.environ["KPART_LIB_DIR"] = old

    def test_init_is_idempotent(self):
        self.assertEqual(kpart.init_library(self.lib), [])
        for d in ("Symbols", "Footprints", "3D Models", "Datasheets"):
            self.assertTrue(os.path.isdir(os.path.join(self.lib, d)))
        self.assertIn("Stockroom", self.read("README.md"))

    def test_git_without_repo(self):
        self.imp("snapmagic")
        self.assertIn("isn't a git repo", kpart.git(self.lib, ["RP2040"]))
        self.assertEqual(kpart.sync_status(self.lib), "none")

    def test_not_a_pdf(self):
        bad = os.path.join(self.tmp, "x.pdf")
        with open(bad, "wb") as f:
            f.write(b"<html>login</html>")
        rep = self.imp("snapmagic", datasheet_file=bad)
        self.assertTrue(any("isn't a PDF" in n for n in rep["notes"]))
        self.assertIn("https://example.com/rp2040.pdf", self.read("Symbols", "Personal.kicad_sym"))

    def test_zip_with_no_kicad_files(self):
        z = os.path.join(self.tmp, "altium.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("RP2040.PcbLib", "x")
        with self.assertRaises(kpart.Failed):
            kpart.import_part(self.lib, "Personal", z)

    def test_zip_slip_is_ignored(self):
        z = os.path.join(self.tmp, "evil.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("../../escape.kicad_mod", "(footprint x)")
        with self.assertRaises(kpart.Failed):
            kpart.import_part(self.lib, "Personal", z)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "escape.kicad_mod")))

    def test_cli_list_and_import(self):
        self.assertEqual(kpart.main([self.zips["samacsys"], "--lib-dir", self.lib, "--mpn", "RP2040"]), 0)
        self.assertEqual(kpart.main(["--list", "--lib-dir", self.lib]), 0)
        self.assertEqual(kpart.main(["nothere.zip", "--lib-dir", self.lib]), 2)


if __name__ == "__main__":
    unittest.main()


class Browser(unittest.TestCase):
    def test_installer_extension_id_matches_the_manifest_key(self):
        import base64
        import hashlib
        import json
        sys.path.insert(0, os.path.join(ROOT, "setup"))
        import install
        with io.open(os.path.join(ROOT, "browser", "extension", "manifest.json"), encoding="utf-8") as f:
            key = json.load(f)["key"]
        digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
        ext_id = "".join(chr(ord("a") + int(c, 16)) for c in digest)
        self.assertEqual(install.EXTENSION_ID, ext_id)

    def test_helper_protocol(self):
        import json
        import struct
        import subprocess
        tmp = tempfile.mkdtemp()
        try:
            lib = os.path.join(tmp, "Stockroom")
            zips = vendor_zips.make(os.path.join(tmp, "zips"))
            msgs = [{"cmd": "hello"},
                    {"cmd": "import", "zip": zips["snapmagic"], "library": "Personal",
                     "want": ["symbol", "footprint"], "meta": {"mpn": "RP2040", "distributor": "Evil"}},
                    {"cmd": "import", "zip": os.path.join(tmp, "missing.zip")},
                    {"cmd": "nope"}]
            data = b"".join(struct.pack("=I", len(b)) + b for b in (json.dumps(m).encode() for m in msgs))
            env = dict(os.environ, KPART_LIB_DIR=lib, HOME=tmp, LOCALAPPDATA=tmp)
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "kpart_host.py"), "chrome-extension://x/"],
                               input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=120)
            out, replies = r.stdout, []
            while out:
                n = struct.unpack("=I", out[:4])[0]
                replies.append(json.loads(out[4:4 + n]))
                out = out[4 + n:]
            self.assertEqual(len(replies), 4, r.stderr.decode())
            self.assertTrue(replies[0]["ok"], replies[0])
            self.assertEqual([lib_["name"] for lib_ in replies[0]["libraries"]], ["Personal"])
            self.assertTrue(replies[1]["ok"], replies[1])
            self.assertEqual(replies[1]["symbols"], ["RP2040"])
            with io.open(os.path.join(lib, "Symbols", "Personal.kicad_sym"), encoding="utf-8") as f:
                self.assertNotIn('"Evil"', f.read())
            self.assertEqual(replies[0]["sync"], "none")
            self.assertFalse(replies[2]["ok"])
            self.assertIn("not found", replies[2]["error"])
            self.assertFalse(replies[3]["ok"])
        finally:
            shutil.rmtree(tmp)

    def test_installer_registers_helper(self):
        if sys.platform == "win32":
            self.skipTest("registry; covered by the Windows CI job")
        import json
        sys.path.insert(0, os.path.join(ROOT, "setup"))
        import install
        tmp = tempfile.mkdtemp()
        old = dict(os.environ)
        try:
            os.environ.update(HOME=tmp, XDG_CONFIG_HOME=os.path.join(tmp, ".config"),
                              XDG_DATA_HOME=os.path.join(tmp, ".local", "share"))
            os.makedirs(os.path.join(tmp, ".config", "google-chrome"))

            class K:
                python, major, version, cli = sys.executable, 10, (10, 0, 0), "kicad-cli"
            ctx = install.Ctx(K(), dry=False)
            ctx.say = lambda m: None
            install.step_browser(ctx)
            found = glob_manifests(tmp)
            self.assertTrue(found)
            with io.open(found[0], encoding="utf-8") as f:
                m = json.load(f)
            self.assertEqual(m["name"], install.HOST_NAME)
            self.assertEqual(m["allowed_origins"], ["chrome-extension://%s/" % install.EXTENSION_ID])
            self.assertTrue(os.access(m["path"], os.X_OK))
            install.unstep_browser(ctx)
            self.assertFalse(glob_manifests(tmp))
        finally:
            os.environ.clear()
            os.environ.update(old)
            shutil.rmtree(tmp)


def glob_manifests(root):
    import glob
    return glob.glob(os.path.join(root, ".config", "*", "NativeMessagingHosts", "*.json")) + \
        glob.glob(os.path.join(root, "Library", "Application Support", "*", "*", "NativeMessagingHosts", "*.json"))
