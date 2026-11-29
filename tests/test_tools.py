"""Unit tests for the parts of kicad-setup that don't need KiCad. Run: python -m unittest discover -s tests"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "setup")]

import install  # noqa: E402
import libtables  # noqa: E402
import kfab  # noqa: E402
import trace_calc as tc  # noqa: E402


class TraceCalc(unittest.TestCase):
    def test_ipc2221_reference_point(self):
        # IPC-2221 chart: 1 A on 1 oz outer copper at 10 C rise needs about 12 mil (0.30 mm)
        self.assertAlmostEqual(tc.width_mm(1.0), 0.30, places=2)

    def test_width_and_current_are_inverse(self):
        for amps, oz, rise, inner in ((3, 1, 10, False), (17, 2, 20, False), (0.5, 0.5, 5, True)):
            w = tc.width_mm(amps, oz, rise, inner)
            self.assertAlmostEqual(tc.current_a(w, oz, rise, inner), amps, places=6)

    def test_inner_layers_need_more_width(self):
        self.assertGreater(tc.width_mm(5, inner=True), 2 * tc.width_mm(5))

    def test_resistance(self):
        # 1 oz (34.79 um), 1 mm wide, 100 mm long, 20 C: 1.72e-8 * 0.1 / (1e-3 * 34.79e-6) = 49.4 mohm
        self.assertAlmostEqual(tc.resistance_ohm(1.0, 100.0, 1.0, 20.0) * 1000, 49.44, places=1)

    def test_vias_grow_with_drill(self):
        self.assertLess(tc.via_current_a(0.3), tc.via_current_a(0.6))

    def test_parsing(self):
        self.assertAlmostEqual(tc.parse_len("100mil"), 2.54)
        self.assertAlmostEqual(tc.parse_len("2.5"), 2.5)
        self.assertAlmostEqual(tc.parse_amps("500mA"), 0.5)
        self.assertAlmostEqual(tc.parse_amps("17A"), 17.0)

    def test_cli(self):
        out = io.StringIO()
        old, sys.stdout = sys.stdout, out
        try:
            self.assertEqual(tc.main(["3A", "--length", "50mm", "--vias"]), 0)
        finally:
            sys.stdout = old
        self.assertIn("min width", out.getvalue())
        self.assertIn("0.3 mm drill", out.getvalue())


class Kfab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def put(self, name, text=""):
        p = os.path.join(self.tmp, name)
        with io.open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_find_project_from_folder_and_files(self):
        for n in ("b.kicad_pro", "b.kicad_sch", "b.kicad_pcb"):
            self.put(n)
        want = ("b", self.tmp, os.path.join(self.tmp, "b.kicad_sch"), os.path.join(self.tmp, "b.kicad_pcb"))
        self.assertEqual(kfab.find_project(self.tmp), want)
        self.assertEqual(kfab.find_project(os.path.join(self.tmp, "b.kicad_pcb")), want)

    def test_find_project_refuses_two(self):
        self.put("a.kicad_pro")
        self.put("b.kicad_pro")
        with self.assertRaises(kfab.Failed):
            kfab.find_project(self.tmp)

    def test_copper_layers(self):
        pcb = self.put("x.kicad_pcb", '(kicad_pcb\n (layers\n  (0 "F.Cu" signal)\n  (4 "In1.Cu" signal)\n'
                                      '  (6 "In2.Cu" signal)\n  (2 "B.Cu" signal)\n  (25 "Edge.Cuts" user)\n )\n)')
        self.assertEqual(kfab.copper_layers(pcb), ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])

    def test_template_is_two_layer(self):
        pcb = os.path.join(ROOT, "templates", "pcbway-2layer", "pcbway-2layer.kicad_pcb")
        self.assertEqual(kfab.copper_layers(pcb), ["F.Cu", "B.Cu"])

    def test_erc_report_counts_per_sheet_violations(self):
        # ERC nests violations under sheets; a reader that only looks at the top level misses them all
        rep = self.put("erc.json", json.dumps({"sheets": [
            {"path": "/", "violations": [{"severity": "error", "type": "pin_not_connected"},
                                         {"severity": "warning", "type": "lib_symbol_mismatch"}]},
            {"path": "/sub/", "violations": [{"severity": "error", "type": "pin_not_connected"}]}]}))
        counts = kfab.count_report(rep)
        self.assertEqual(counts["violations"][("error", "pin_not_connected")], 2)
        self.assertEqual(kfab.summarise("ERC", counts), 2)

    def test_drc_report_sections(self):
        rep = self.put("drc.json", json.dumps({
            "violations": [{"severity": "warning", "type": "silk_overlap"}],
            "unconnected_items": [{"severity": "error", "type": "unconnected_items"}],
            "schematic_parity": []}))
        self.assertEqual(kfab.summarise("DRC", kfab.count_report(rep)), 1)

    def test_jlc_pos(self):
        pos = self.put("p.csv", 'Ref,Val,Package,PosX,PosY,Rot,Side\n"C1","10u","C_0603",1.0,-2.0,90.0,top\n'
                                '"U1","X","SOIC-8",3.0,-4.0,0.0,bottom\n')
        kfab.jlc_pos(pos)
        with io.open(pos, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], "Designator,Val,Package,Mid X,Mid Y,Rotation,Layer")
        self.assertTrue(lines[1].endswith(",Top") and lines[2].endswith(",Bottom"))

    def test_args(self):
        a = kfab.parse(["proj", "--skip", "step, render", "--fab", "jlcpcb"])
        self.assertEqual((a.project, a.skip, a.fab), ("proj", ["step", "render"], "jlcpcb"))
        with self.assertRaises(SystemExit):
            kfab.parse(["--skip", "gerberz"])


class FakeKiCad(object):
    def __init__(self, root):
        self.cli, self.python, self.version, self.major = "kicad-cli", sys.executable, (10, 0, 0), 10
        self.config_dir = os.path.join(root, "config")
        self.data_dir = os.path.join(root, "data")
        self.plugins_dir = os.path.join(self.data_dir, "scripting", "plugins")
        self.template_dir = os.path.join(self.data_dir, "template")


class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.k = FakeKiCad(self.tmp)
        os.makedirs(self.k.config_dir)
        self.ctx = install.Ctx(self.k, dry=False)
        self.ctx.say = lambda msg: None
        self.sym = os.path.join(self.k.config_dir, "sym-lib-table")
        with io.open(self.sym, "w", encoding="utf-8") as f:
            f.write('(sym_lib_table\n  (version 7)\n  (lib (name "Device")(type "KiCad")(uri "x")(options "")'
                    '(descr "d"))\n)\n')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def read(self, p):
        with io.open(p, encoding="utf-8") as f:
            return f.read()

    def test_lib_table_add_is_idempotent_and_removable(self):
        original = self.read(self.sym)
        row = libtables.lib_row("Personal", "${KICAD_SETUP_LIB}/Personal.kicad_sym", "Personal from kicad-setup")
        self.assertEqual(libtables.set_row(self.sym, "Personal", row), "added")
        once = self.read(self.sym)
        self.assertEqual(libtables.set_row(self.sym, "Personal", row), "unchanged")
        self.assertEqual(once.count('(name "Personal")'), 1)
        self.assertIn('(name "Device")', once)
        self.assertTrue(once.rstrip().endswith(")"))
        self.assertEqual(self.read(self.sym + ".kicad-setup.bak"), original)
        self.assertEqual(libtables.our_rows(self.sym), ["Personal"])
        self.assertEqual(libtables.set_row(self.sym, "Personal", None), "removed")
        self.assertEqual(self.read(self.sym), original)

    def test_lib_table_leaves_a_foreign_library_alone(self):
        libtables.set_row(self.sym, "Personal", libtables.lib_row("Personal", "/else.kicad_sym", "mine"))
        before = self.read(self.sym)
        row = libtables.lib_row("Personal", "y", "from kicad-setup")
        self.assertEqual(libtables.set_row(self.sym, "Personal", row), "foreign")
        self.assertEqual(self.read(self.sym), before)

    def test_register_both_tables(self):
        fp = os.path.join(self.k.config_dir, "fp-lib-table")
        with io.open(fp, "w", encoding="utf-8") as f:
            f.write("(fp_lib_table\n  (version 7)\n)\n")
        res = libtables.register(self.k.config_dir, "Power")
        self.assertEqual(res, {"sym-lib-table": "added", "fp-lib-table": "added"})
        self.assertIn('${KICAD_SETUP_LIB}/Footprints/Power.pretty', self.read(fp))
        libtables.unregister(self.k.config_dir, "Power")
        self.assertNotIn("Power", self.read(fp))

    def test_path_var(self):
        cfg = os.path.join(self.k.config_dir, "kicad_common.json")
        with io.open(cfg, "w", encoding="utf-8") as f:
            json.dump({"environment": {"show_warning_dialog": False, "vars": None}, "system": {"x": 1}}, f)
        self.assertTrue(libtables.set_path_var(self.k.config_dir, "/repo/library"))
        d = json.loads(self.read(cfg))
        self.assertEqual(d["environment"]["vars"], {libtables.LIB_VAR: "/repo/library"})
        self.assertEqual(d["system"], {"x": 1})
        self.assertFalse(libtables.set_path_var(self.k.config_dir, "/repo/library"))
        libtables.set_path_var(self.k.config_dir, None)
        self.assertIsNone(json.loads(self.read(cfg))["environment"]["vars"])

    def test_plugin_loader_is_valid_python(self):
        install.step_plugins(self.ctx)
        src = self.read(os.path.join(self.k.plugins_dir, install.PLUGIN_PKG, "__init__.py"))
        compile(src, "__init__.py", "exec")
        self.assertIn(repr(self.ctx.deps), src)

    def test_templates_copy_and_remove(self):
        install.step_templates(self.ctx)
        dest = os.path.join(self.k.template_dir, "pcbway-2layer")
        for f in ("pcbway-2layer.kicad_pro", "meta/info.html", ".github/workflows/kicad.yml"):
            self.assertTrue(os.path.exists(os.path.join(dest, f)), f)
        install.unstep_templates(self.ctx)
        self.assertFalse(os.path.exists(dest))

    def test_launchers(self):
        self.ctx.bin = os.path.join(self.tmp, "bin")
        install.step_commands(self.ctx)
        names = sorted(os.listdir(self.ctx.bin))
        expected = sorted(n + (".cmd" if install.kicadenv.WIN else "") for n in install.COMMANDS)
        self.assertEqual(names, expected)
        install.unstep_commands(self.ctx)
        self.assertEqual(os.listdir(self.ctx.bin), [])


class Template(unittest.TestCase):
    def test_project_file(self):
        p = os.path.join(ROOT, "templates", "pcbway-2layer", "pcbway-2layer.kicad_pro")
        with io.open(p, encoding="utf-8") as f:
            d = json.load(f)
        rules = d["board"]["design_settings"]["rules"]
        self.assertEqual(rules["min_track_width"], 0.15)
        self.assertEqual(rules["min_through_hole_diameter"], 0.3)
        self.assertEqual({c["name"] for c in d["net_settings"]["classes"]},
                         {"Default", "Power", "HighCurrent", "Mains"})
        self.assertEqual(d["meta"]["filename"], "pcbway-2layer.kicad_pro")

    def test_dru_parens_balance(self):
        p = os.path.join(ROOT, "templates", "pcbway-2layer", "pcbway-2layer.kicad_dru")
        with io.open(p, encoding="utf-8") as f:
            text = "".join(line.split("#")[0] for line in f)
        depth = 0
        for ch in text:
            depth += {"(": 1, ")": -1}.get(ch, 0)
            self.assertGreaterEqual(depth, 0)
        self.assertEqual(depth, 0)


if __name__ == "__main__":
    unittest.main()
