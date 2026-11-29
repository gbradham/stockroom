# Personal library

Your own symbols, footprints and 3D models, in git so every computer has the same ones.

| Path | What | KiCad sees it as |
|---|---|---|
| `Personal.kicad_sym` | symbols | the **Personal** symbol library |
| `Personal.pretty/` | footprints, one `.kicad_mod` each | the **Personal** footprint library |
| `3d/` | STEP / WRL models for those footprints | `${KICAD_SETUP_LIB}/3d/<file>.step` |

The installer registers both libraries in KiCad's global tables through the `${KICAD_SETUP_LIB}` path
variable (Preferences > Configure Paths), which points here. Clone this repo somewhere else and run the
installer again: the variable moves with it.

**3D models:** in the footprint editor, Footprint Properties > 3D Models, give the path as
`${KICAD_SETUP_LIB}/3d/MyPart.step`, never an absolute path, or the model goes missing on the next computer
(and in `kfab`'s STEP export, which your mechanical CAD reads).

**Adding parts from LCSC:** `kpart C2040` (any LCSC part number) does all of this for you; add `--commit`.

**Adding parts by hand:** draw them in KiCad's symbol and footprint editors, choosing the Personal library when you
save, then commit. For parts from a supplier (SnapEDA, Ultra Librarian, Mouser/Digikey's Samacsys), import
the symbol with File > Import Symbol and copy the `.kicad_mod` into `Personal.pretty/` and the model into
`3d/`, then fix the model path as above.

Keep project-only parts (a custom connector for one board) in that project's own library instead, so the
project still opens on a computer without this repo.
