"""Zips laid out like the KiCad downloads from SnapMagic, Ultra Librarian and SamacSys (Component Search
Engine, Mouser's "ECAD Model"), with small but valid KiCad 6 files, for testing kpart without the sites.

    python tests/fixtures/vendor_zips.py OUT_DIR     writes snapmagic.zip, ultralibrarian.zip, samacsys.zip
"""
import os
import sys
import zipfile

SYMBOL = '''(kicad_symbol_lib (version 20211014) (generator {gen})
  (symbol "{name}" (in_bom yes) (on_board yes)
    (property "Reference" "U" (id 0) (at 0 12.7 0)
      (effects (font (size 1.27 1.27)))
    )
    (property "Value" "{name}" (id 1) (at 0 -12.7 0)
      (effects (font (size 1.27 1.27)))
    )
    (property "Footprint" "{fp_ref}" (id 2) (at 0 0 0)
      (effects (font (size 1.27 1.27)) hide)
    )
    (property "Datasheet" "" (id 3) (at 0 0 0)
      (effects (font (size 1.27 1.27)) hide)
    )
    (symbol "{name}_0_0"
      (rectangle (start -10.16 10.16) (end 10.16 -10.16)
        (stroke (width 0.254) (type default) (color 0 0 0 0))
        (fill (type background))
      )
      (pin power_in line (at 15.24 5.08 180) (length 5.08)
        (name "IOVDD" (effects (font (size 1.016 1.016))))
        (number "1" (effects (font (size 1.016 1.016))))
      )
      (pin bidirectional line (at -15.24 5.08 0) (length 5.08)
        (name "GPIO0" (effects (font (size 1.016 1.016))))
        (number "2" (effects (font (size 1.016 1.016))))
      )
    )
  )
)
'''

FOOTPRINT = '''(footprint "{fp}" (version 20211014) (generator {gen})
  (layer "F.Cu")
  (attr smd)
  (fp_text reference "REF**" (at 0 -5) (layer "F.SilkS")
    (effects (font (size 1 1) (thickness 0.15)))
  )
  (fp_text value "{fp}" (at 0 5) (layer "F.Fab")
    (effects (font (size 1 1) (thickness 0.15)))
  )
  (fp_line (start -3.5 -3.5) (end 3.5 -3.5) (layer "F.SilkS") (width 0.12))
  (pad "1" smd rect (at -3.45 -0.2) (size 0.85 0.2) (layers "F.Cu" "F.Paste" "F.Mask"))
  (pad "2" smd rect (at -3.45 0.2) (size 0.85 0.2) (layers "F.Cu" "F.Paste" "F.Mask"))
{model})
'''

MODULE_V5 = '''(module {fp} (layer F.Cu) (tedit 5F000000)
  (fp_text reference REF** (at 0 -5) (layer F.SilkS) (effects (font (size 1 1) (thickness 0.15))))
  (pad 1 smd rect (at -3.45 -0.2) (size 0.85 0.2) (layers F.Cu F.Paste F.Mask))
)
'''

STEP = "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{name}'),'2;1');\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"


def model_line(path):
    return ('  (model "%s"\n    (offset (xyz 0 0 0))\n    (scale (xyz 1 1 1))\n    (rotate (xyz 0 0 0))\n  )\n'
            % path) if path else ""


def make(out_dir, name="RP2040", fp="QFN50P700X700X90-57N"):
    os.makedirs(out_dir, exist_ok=True)
    zips = {}

    # SnapMagic: flat; symbol's Footprint has no library prefix; model referenced relative to the project
    p = os.path.join(out_dir, "snapmagic.zip")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("%s.kicad_sym" % name, SYMBOL.format(gen="SnapEDA", name=name, fp_ref=fp))
        z.writestr("%s.kicad_mod" % fp, FOOTPRINT.format(gen="SnapEDA", fp=fp,
                                                         model=model_line("${KIPRJMOD}/%s.step" % name)))
        z.writestr("%s.step" % name, STEP.format(name=name))
        z.writestr("how-to-import.htm", "<html>import instructions</html>")
    zips["snapmagic"] = p

    # Ultra Librarian: nested per tool; KiCad 5 and KiCad 6 copies; STEP in its own folder; no model line
    p = os.path.join(out_dir, "ultralibrarian.zip")
    base = "ul_%s/" % name
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(base + "KiCADv6/2026-11-29_12-00-00/%s.kicad_sym" % name,
                   SYMBOL.format(gen="UltraLibrarian", name=name, fp_ref="footprints:" + fp))
        z.writestr(base + "KiCADv6/2026-11-29_12-00-00/footprints.pretty/%s.kicad_mod" % fp,
                   FOOTPRINT.format(gen="UltraLibrarian", fp=fp, model=""))
        z.writestr(base + "KiCAD/2026-11-29_12-00-00/footprints.pretty/%s.kicad_mod" % fp, MODULE_V5.format(fp=fp))
        z.writestr(base + "STEP/%s.step" % name, STEP.format(name=name))
        z.writestr(base + "Altium/%s.PcbLib" % name, "binary")
    zips["ultralibrarian"] = p

    # SamacSys: <name>/KiCad/ with the symbol and footprint, 3D/ with .stp, an absolute model path
    p = os.path.join(out_dir, "samacsys.zip")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("%s/KiCad/%s.kicad_sym" % (name, name),
                   SYMBOL.format(gen="SamacSys", name=name, fp_ref="%s:%s" % (name, fp)))
        z.writestr("%s/KiCad/%s.kicad_mod" % (name, fp),
                   FOOTPRINT.format(gen="SamacSys", fp=fp, model=model_line("C:/SamacSys_PCB_Library/%s.stp" % name)))
        z.writestr("%s/3D/%s.stp" % (name, name), STEP.format(name=name))
        z.writestr("%s/Eagle/%s.lbr" % (name, name), "<eagle/>")
    zips["samacsys"] = p
    return zips


if __name__ == "__main__":
    for k, v in make(sys.argv[1] if len(sys.argv) > 1 else ".").items():
        print(k, v)
