"""The installer's Stockroom step: creating it, moving parts from earlier layouts, syncing through git."""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "setup"), os.path.join(ROOT, "tests", "fixtures")]

import kpart  # noqa: E402
import stockroom  # noqa: E402
import vendor_zips  # noqa: E402

OLD_SYMBOL_LIB = '''(kicad_symbol_lib (version 20211014) (generator kicad_symbol_editor)
  (symbol "OLDPART" (in_bom yes) (on_board yes)
    (property "Reference" "U" (id 0) (at 0 0 0) (effects (font (size 1.27 1.27))))
    (property "Datasheet" "${KICAD_SETUP_DATASHEETS}/OLDPART.pdf" (id 3) (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
  )
)
'''
OLD_FOOTPRINT = '(footprint "OLDFP" (layer "F.Cu")\n  (model "${STOCKROOM_LIB}/3d/OLDFP.step")\n)\n'


@unittest.skipUnless(shutil.which("git"), "needs git")
class Stockroom(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ)
        os.environ.update(HOME=self.tmp, LOCALAPPDATA=self.tmp, XDG_DATA_HOME=os.path.join(self.tmp, "data"),
                          GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                          GIT_COMMITTER_EMAIL="t@t")
        self.old_repo_library = stockroom.OLD_REPO_LIBRARY
        stockroom.OLD_REPO_LIBRARY = os.path.join(self.tmp, "old-repo-library")
        kpart._kicad[:] = [None]
        self.log = []

    def tearDown(self):
        stockroom.OLD_REPO_LIBRARY = self.old_repo_library
        kpart._kicad[:] = []
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.tmp)

    def setup_(self, lib, url=None):
        notes = []
        stockroom.setup(lib, url, self.log.append, notes, interactive=False)
        return notes

    def test_create_without_sync_is_a_local_git_repo(self):
        lib = os.path.join(self.tmp, "Documents", "Stockroom")
        self.setup_(lib)
        self.assertEqual(kpart.libraries(lib), ["Personal"])
        self.assertEqual(kpart.sync_status(lib), "local")
        self.assertEqual(self.setup_(lib), [])          # again: nothing to do, no errors

    def test_moves_parts_from_the_old_repo_library(self):
        old = stockroom.OLD_REPO_LIBRARY
        os.makedirs(os.path.join(old, "Personal.pretty"))
        os.makedirs(os.path.join(old, "3d"))
        with io.open(os.path.join(old, "Personal.kicad_sym"), "w", encoding="utf-8") as f:
            f.write(OLD_SYMBOL_LIB)
        with io.open(os.path.join(old, "Personal.pretty", "OLDFP.kicad_mod"), "w", encoding="utf-8") as f:
            f.write(OLD_FOOTPRINT)
        with open(os.path.join(old, "3d", "OLDFP.step"), "w") as f:
            f.write("step")
        prev = os.path.join(self.tmp, "Documents", "Add to KiCad", "Datasheets")
        os.makedirs(prev)
        with open(os.path.join(prev, "OLDPART.pdf"), "wb") as f:
            f.write(b"%PDF-1.4")
        lib = os.path.join(self.tmp, "Documents", "Stockroom")
        self.setup_(lib)
        sym = io.open(kpart.sym_path(lib, "Personal"), encoding="utf-8").read()
        self.assertIn('"OLDPART"', sym)
        self.assertIn("${STOCKROOM_LIB}/Datasheets/OLDPART.pdf", sym)
        fp = io.open(os.path.join(lib, "Footprints", "Personal.pretty", "OLDFP.kicad_mod"), encoding="utf-8").read()
        self.assertIn("${STOCKROOM_LIB}/3D Models/OLDFP.step", fp)
        self.assertTrue(os.path.exists(os.path.join(lib, "3D Models", "OLDFP.step")))
        self.assertTrue(os.path.exists(os.path.join(lib, "Datasheets", "OLDPART.pdf")))
        self.assertTrue(os.path.exists(os.path.join(old, "Personal.kicad_sym")), "originals are left alone")
        self.assertTrue(os.path.exists(prev), "the old datasheets stay where they were")

    def test_empty_old_datasheet_folder_is_removed(self):
        prev = os.path.join(self.tmp, "Documents", "Add to KiCad", "Datasheets")
        os.makedirs(prev)
        self.setup_(os.path.join(self.tmp, "Documents", "Stockroom"))
        self.assertFalse(os.path.exists(os.path.dirname(prev)))

    def test_sync_between_two_computers(self):
        remote = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        url = "file://" + remote.replace("\\", "/")
        pc1, pc2 = os.path.join(self.tmp, "pc1", "Stockroom"), os.path.join(self.tmp, "pc2", "Stockroom")
        zips = vendor_zips.make(os.path.join(self.tmp, "zips"))

        self.setup_(pc1, url)
        self.assertEqual(kpart.sync_status(pc1), "remote")
        kpart.import_part(pc1, "Personal", zips["samacsys"], meta={"mpn": "RP2040"})
        self.assertEqual(kpart.git(pc1, ["RP2040"], push=True), "committed and pushed")

        self.setup_(pc2, url)
        self.assertEqual([p["name"] for p in kpart.library_parts(pc2, "Personal")], ["RP2040"])
        kpart.create_library(pc2, "Power", register=False)
        kpart.import_part(pc2, "Power", zips["snapmagic"], meta={"mpn": "RP2040"})
        self.assertEqual(kpart.git(pc2, ["Power"], push=True), "committed and pushed")

        self.setup_(pc1)                                      # a later install pulls
        self.assertEqual(kpart.libraries(pc1), ["Personal", "Power"])

    def test_existing_parts_meet_a_full_repo(self):
        remote = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        url = "file://" + remote.replace("\\", "/")
        zips = vendor_zips.make(os.path.join(self.tmp, "zips"))
        pc1 = os.path.join(self.tmp, "pc1", "Stockroom")
        self.setup_(pc1, url)
        kpart.import_part(pc1, "Personal", zips["samacsys"], meta={"mpn": "RP2040"})
        kpart.git(pc1, ["RP2040"], push=True)
        # pc2 used the Stockroom without sync first, and has its own part
        pc2 = os.path.join(self.tmp, "pc2", "Stockroom")
        self.setup_(pc2)
        kpart.create_library(pc2, "Mine", register=False)
        kpart.import_part(pc2, "Mine", zips["snapmagic"], meta={"mpn": "X1"})
        kpart.git(pc2, ["X1"])
        self.setup_(pc2, url)
        self.assertEqual(kpart.libraries(pc2), ["Mine", "Personal"])
        self.assertEqual([p["name"] for p in kpart.library_parts(pc2, "Personal")], ["RP2040"])

    def test_unreachable_repo(self):
        with self.assertRaises(stockroom.SyncError):
            self.setup_(os.path.join(self.tmp, "Stockroom"), "file:///nonexistent/repo.git")


if __name__ == "__main__":
    unittest.main()


class FromKicadSetup(unittest.TestCase):
    """Upgrading a computer that had this tool when it was called kicad-setup."""

    def test_repo_shorthand(self):
        self.assertEqual(stockroom.normalize_url("gbradham/stockroom_gbradham"),
                         "https://github.com/gbradham/stockroom_gbradham.git")
        self.assertEqual(stockroom.normalize_url("git@github.com:a/b.git"), "git@github.com:a/b.git")
        self.assertEqual(stockroom.normalize_url("https://example.com/x.git"), "https://example.com/x.git")

    def test_old_path_variables_are_rewritten(self):
        tmp = tempfile.mkdtemp()
        try:
            lib = os.path.join(tmp, "Stockroom")
            kpart.init_library(lib)
            fp_dir = os.path.join(lib, "Footprints", "Personal.pretty")
            with io.open(os.path.join(fp_dir, "X.kicad_mod"), "w", encoding="utf-8") as f:
                f.write('(footprint "X"\n  (model "${KICAD_SETUP_LIB}/3D Models/X.step")\n)\n')
            sym = kpart.sym_path(lib, "Personal")
            with io.open(sym, "a", encoding="utf-8") as f:
                f.write('; "${KICAD_SETUP_LIB}/Datasheets/X.pdf"\n')
            self.assertEqual(stockroom.upgrade_paths(lib, lambda m: None), 2)
            with io.open(os.path.join(fp_dir, "X.kicad_mod"), encoding="utf-8") as f:
                self.assertIn("${STOCKROOM_LIB}/3D Models/X.step", f.read())
            with io.open(sym, encoding="utf-8") as f:
                self.assertIn("${STOCKROOM_LIB}/Datasheets/X.pdf", f.read())
            self.assertEqual(stockroom.upgrade_paths(lib, lambda m: None), 0)
        finally:
            shutil.rmtree(tmp)

    def test_old_table_rows_count_as_ours(self):
        import libtables
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "sym-lib-table")
            with io.open(path, "w", encoding="utf-8") as f:
                f.write('(sym_lib_table\n  (version 7)\n'
                        '  (lib (name "Personal")(type "KiCad")(uri "${KICAD_SETUP_LIB}/Personal.kicad_sym")'
                        '(options "")(descr "Personal library from kicad-setup"))\n)\n')
            self.assertEqual(libtables.our_rows(path), ["Personal"])
            row = libtables.lib_row("Personal", "${STOCKROOM_LIB}/Symbols/Personal.kicad_sym",
                                    "Personal library from stockroom")
            self.assertEqual(libtables.set_row(path, "Personal", row), "added")
            with io.open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertEqual(text.count('(name "Personal")'), 1)
            self.assertIn("${STOCKROOM_LIB}/Symbols/Personal.kicad_sym", text)
        finally:
            shutil.rmtree(tmp)
