"""kpart's merge into the Personal library, tested on output shaped like easyeda2kicad's (no network)."""
import io
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import kpart  # noqa: E402

HEADER = '(kicad_symbol_lib\n  (version 20231120)\n  (generator "kicad_symbol_editor")\n  (generator_version "8.0")\n)\n'


def symbol(name, lcsc, fp):
    return ('(symbol "%s"\n    (in_bom yes)\n    (property "Reference" "U" (at 0 0 0))\n'
            '    (property "Footprint" "Personal:%s" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
            '    (property "LCSC Part" "%s" (at 0 0 0))\n'
            '    (property "Description" "has (parens) and \\"quotes\\"" (at 0 0 0))\n'
            '    (symbol "%s_0_1" (rectangle (start -5 5) (end 5 -5)))\n'
            '    (symbol "%s_1_1" (pin input line (at -7.62 0 0) (length 2.54) (name "A") (number "1")))\n'
            '  )' % (name, fp, lcsc, name, name))


def footprint(name, model_path):
    return ('(footprint "%s"\n  (layer "F.Cu")\n  (property "LCSC Part" "C1")\n'
            '  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu"))\n'
            '  (model "%s"\n    (offset (xyz 0 0 0))\n  )\n)\n' % (name, model_path))


class KPart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lib = os.path.join(self.tmp, "library")
        os.makedirs(os.path.join(self.lib, "Personal.pretty"))
        self.write(os.path.join(self.lib, "Personal.kicad_sym"), HEADER)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, path):
        with io.open(path, encoding="utf-8") as f:
            return f.read()

    def stage(self, name="RP2040", lcsc="C2040", fp="LQFN-56", models=(".step", ".wrl")):
        """A folder shaped like easyeda2kicad --full --output <stage>/Personal.kicad_sym makes."""
        out = os.path.join(self.tmp, "stage-" + name, "Personal")
        self.write(out + ".kicad_sym", HEADER[:-2] + "\n  " + symbol(name, lcsc, fp) + "\n)\n")
        self.write(os.path.join(out + ".pretty", fp + ".kicad_mod"),
                   footprint(fp, "C:/Users/x/AppData/Temp/kpart-1/Personal.3dshapes/%s.wrl" % fp))
        for ext in models:
            self.write(os.path.join(out + ".3dshapes", fp + ext), "model")
        return out

    def test_symbols_parser_ignores_nested_symbols_and_strings(self):
        text = HEADER[:-2] + "\n  " + symbol("A", "C1", "F") + "\n  " + symbol("B", "C2", "G") + "\n)\n"
        self.assertEqual([n for n, _, _ in kpart.top_level_symbols(text)], ["A", "B"])
        self.assertEqual(kpart.lib_header(text).strip(), HEADER.strip())

    def test_install_merges_everything(self):
        rep = kpart.install_parts(self.stage(), self.lib, overwrite=False)
        self.assertEqual(rep["symbols"], ["RP2040"])
        self.assertEqual(rep["footprints"], ["LQFN-56"])
        self.assertEqual(sorted(rep["models"]), ["LQFN-56.step", "LQFN-56.wrl"])
        sym = self.read(os.path.join(self.lib, "Personal.kicad_sym"))
        self.assertIn('(property "LCSC" "C2040"', sym)
        self.assertNotIn("LCSC Part", sym)
        self.assertIn('"Personal:LQFN-56"', sym)
        self.assertTrue(sym.startswith("(kicad_symbol_lib") and sym.rstrip().endswith(")"))
        self.assertEqual(len(kpart.top_level_symbols(sym)), 1)
        fp = self.read(os.path.join(self.lib, "Personal.pretty", "LQFN-56.kicad_mod"))
        self.assertIn('(model "${KICAD_SETUP_LIB}/3d/LQFN-56.step"', fp)
        self.assertTrue(os.path.exists(os.path.join(self.lib, "3d", "LQFN-56.step")))

    def test_wrl_only_model(self):
        kpart.install_parts(self.stage(models=(".wrl",)), self.lib, overwrite=False)
        fp = self.read(os.path.join(self.lib, "Personal.pretty", "LQFN-56.kicad_mod"))
        self.assertIn('(model "${KICAD_SETUP_LIB}/3d/LQFN-56.wrl"', fp)

    def test_second_part_is_appended(self):
        kpart.install_parts(self.stage(), self.lib, overwrite=False)
        kpart.install_parts(self.stage("ESP32", "C82899", "QFN-48"), self.lib, overwrite=False)
        sym = self.read(os.path.join(self.lib, "Personal.kicad_sym"))
        self.assertEqual([n for n, _, _ in kpart.top_level_symbols(sym)], ["RP2040", "ESP32"])

    def test_existing_part_is_kept_unless_overwrite(self):
        kpart.install_parts(self.stage(), self.lib, overwrite=False)
        sym_path = os.path.join(self.lib, "Personal.kicad_sym")
        self.write(sym_path, self.read(sym_path).replace('"C2040"', '"EDITED"'))
        rep = kpart.install_parts(self.stage(), self.lib, overwrite=False)
        self.assertEqual(rep["symbols"], [])
        self.assertIn("symbol RP2040", rep["skipped"])
        self.assertIn('"EDITED"', self.read(sym_path))
        rep = kpart.install_parts(self.stage(), self.lib, overwrite=True)
        self.assertEqual(rep["symbols"], ["RP2040"])
        text = self.read(sym_path)
        self.assertIn('"C2040"', text)
        self.assertNotIn('"EDITED"', text)
        self.assertEqual(len(kpart.top_level_symbols(text)), 1)

    def test_rejects_bad_ids(self):
        self.assertEqual(kpart.main(["2040", "--library", self.lib]), 2)

    def test_multiline_fields_as_easyeda2kicad_writes_them(self):
        text = '(symbol "X"\n    (property\n      "LCSC Part"\n      "C2040"\n      (at 0 0 0)\n    )\n  )'
        out = kpart.tidy_fields(text)
        self.assertIn('(property\n      "LCSC"\n      "C2040"', out)
        self.assertNotIn("LCSC Part", out)

    def test_list(self):
        kpart.install_parts(self.stage(), self.lib, overwrite=False)
        self.assertEqual(kpart.main(["--list", "--library", self.lib]), 0)


if __name__ == "__main__":
    unittest.main()
