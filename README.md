# kicad-setup

My KiCad setup, in one repo: run one line on a new computer and get KiCad, the plugins, a PCBWay-ready
project template, my personal library and a few command-line tools, all set up the same way every time.

[![test](https://github.com/gbradham/kicad-setup/actions/workflows/test.yml/badge.svg)](https://github.com/gbradham/kicad-setup/actions/workflows/test.yml)

## Install on a new computer

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/gbradham/kicad-setup/main/bootstrap.ps1 | iex
```

**macOS / Linux**:

```bash
curl -fsSL https://raw.githubusercontent.com/gbradham/kicad-setup/main/bootstrap.sh | sh
```

These clone this repo into `~/kicad-setup` (`%USERPROFILE%\kicad-setup` on Windows) and run the installer.
If KiCad is missing, the installer offers to install it first (winget on Windows, Homebrew on macOS, the
official KiCad 10 PPA on Ubuntu, the distro's package elsewhere). Run the same line again to update.

**Before you run it:** open KiCad once and accept the default libraries, then close it. The library step
needs KiCad's library tables to exist, and KiCad must be closed while they are edited. If you skip this, the
installer tells you and you just run it again afterwards.

Already cloned? Run `install.ps1` (Windows: `powershell -ExecutionPolicy Bypass -File install.ps1`) or
`./install.sh`.

## What you get

| | What | Where it comes from |
|---|---|---|
| **KiCad** | 10 (or whatever is newest), if it isn't installed | winget / Homebrew / PPA |
| **Interactive HTML BOM** | toolbar button in the PCB editor, and the `ibom` command | PyPI, pinned in `requirements-nodeps.txt` |
| **KiKit** | panelization and "show/hide references" buttons, and the `kikit` command | PyPI, pinned in `requirements.txt` |
| **`kfab`** | ERC + DRC + every fab file in one command (below) | `tools/kfab.py` |
| **`kpart`** | any LCSC / EasyEDA part (1M+) into your Personal library: symbol, footprint, 3D model (below) | `tools/kpart.py` + easyeda2kicad |
| **`trace-calc`** | trace width / current / voltage drop / via count calculator (below) | `tools/trace_calc.py` |
| **PCBWay template** | File > New Project > New Project from Template > *PCBWay 2-layer* | `templates/pcbway-2layer/` |
| **Personal library** | a *Personal* symbol and footprint library, plus 3D models, kept in git | `library/` |

Nothing is installed into KiCad's program folder and no admin rights are needed. The Python packages go
into a private folder (`%LOCALAPPDATA%\kicad-setup` or `~/.local/share/kicad-setup`). Inside KiCad they load
*after* KiCad's own packages, so they can't break KiCad. The commands (`kfab`, `trace-calc`, `kpart`, `kikit`, `ibom`) go into `%LOCALAPPDATA%\kicad-setup\bin`
(added to your PATH) or `~/.local/bin`.

## kfab: from project to order in one command

```bash
kfab                       # in a project folder
kfab path/to/board         # a folder, or any of its .kicad_pro / .kicad_pcb / .kicad_sch files
kfab --fab jlcpcb          # JLCPCB column names and origin (default: pcbway)
kfab --check-only          # only ERC and DRC
kfab --skip step,render    # leave steps out
```

It runs ERC, then DRC with schematic parity, prints a summary, and writes to `fab/`:

| File | For |
|---|---|
| `<name>_gerbers.zip` | the board order (Gerbers + Excellon drill, PTH and NPTH separate) |
| `<name>_bom.csv` | assembly: grouped by value + footprint, DNP parts left out, MPN / Manufacturer / LCSC columns |
| `<name>_pos.csv` | assembly: pick-and-place, both sides, mm |
| `<name>_ibom.html` | hand assembly and bring-up: click a part, see where it goes |
| `<name>_schematic.pdf`, `<name>_board.pdf` | review |
| `<name>.step` | the 3D model with tracks and pours, for SOLIDWORKS / Fusion / FreeCAD fit checks |
| `<name>_top.png`, `<name>_bottom.png` | renders (KiCad 9+) |
| `reports/erc.json`, `reports/drc.json` | the full reports |

It exits with 1 if ERC or DRC has errors (the files are still made, so you can look), which is what makes
the CI check below fail. Needs KiCad 8 or newer.

Add the fields `MPN`, `Manufacturer` (and `LCSC` for JLCPCB) to your symbols and they flow into the BOM.

## kpart: any LCSC part into your library

```bash
kpart C2040                 # RP2040: symbol, footprint and 3D model
kpart C2040 C14663 C25804   # several at once
kpart C2040 --commit        # and commit it, so every computer gets it on the next pull
kpart C2040 --overwrite     # replace a part you already have
kpart --list                # what's in the Personal library
```

The C-number is the "LCSC Part #" on the part's page at lcsc.com or jlcpcb.com/parts. LCSC has symbols,
footprints and 3D models for over a million parts; `kpart` converts one with
[easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) and files it in `library/`:

- the symbol goes in **Personal**, pointing at its footprint, with `LCSC`, `MPN`, `Manufacturer` and
  `Datasheet` filled in (so `kfab`'s BOM is complete for PCBWay or JLCPCB assembly);
- the footprint goes in **Personal.pretty**, its 3D model linked as `${KICAD_SETUP_LIB}/3d/<model>.step`, so
  it shows in the 3D viewer and in `kfab`'s STEP export on every computer;
- the model files go in `library/3d/`.

Parts you already have are kept unless you pass `--overwrite`, so your own fixes survive.
These are community-drawn parts: **check pin 1, the pads and the pinout against the datasheet** before you
order a board with a new one.

For parts LCSC doesn't stock, download the KiCad zip from SnapMagic, Ultra Librarian or Mouser/DigiKey's
"ECAD model" link and import it with the **Impart** plugin (Plugin and Content Manager), saving into Personal.

## trace-calc

```text
$ trace-calc 17A --oz 2 --rise 20 --length 60mm --vias
17.00 A, 2 oz outer layer, 20 C rise:  min width 4.94 mm (194 mil)
over 60.0 mm at 45 C:  3.30 mohm, 56 mV drop, 0.95 W
vias (25 um plating, 20 C rise), for 17.00 A:
  0.3 mm drill: 1.29 A each -> 14 via(s)
  ...
$ trace-calc --width 9mm --oz 2
9.00 mm (354 mil), 2 oz outer layer, 10 C rise:  carries 19.36 A
```

IPC-2221, the same formula as KiCad's PCB Calculator, plus resistance, drop, heat and via counts in one go.
It's a floor, not a guarantee: check high-current boards against IPC-2152 or with a thermal camera.

## The PCBWay 2-layer template

New Project from Template > *PCBWay 2-layer* gives you:

- **Constraints** inside PCBWay's standard service with margin: 0.15 mm track and space, 0.3 mm drill,
  0.6 / 0.3 mm vias, 0.13 mm annular ring, 0.3 mm copper to edge, 0.8 mm silk text.
- **Net classes**: Default (0.25 mm), Power (0.8 mm), HighCurrent (2 mm, 0.4 mm space), Mains (3 mm space,
  2 mm from the edge). Assign them in Schematic Setup > Net Classes, by pattern or with net class labels.
- **Custom DRC rules** (`.kicad_dru`) for what the constraints page can't say: slot widths, HighCurrent
  minimum track on outer layers, Mains clearance to everything else.
- A 100 x 80 mm outline to resize, a `.gitignore`, and **`.github/workflows/kicad.yml`**: push the project to
  GitHub and every push runs ERC, DRC and `kfab` on real KiCad 10, with the fab files attached to the run.
  A red check means the board has errors.

For 2 oz copper, set it in Board Setup > Physical Stackup (and pick 2 oz in PCBWay's order form).

## Personal library

See [`library/README.md`](library/README.md). Short version: save your own symbols to *Personal*, footprints
to *Personal.pretty*, models to `library/3d/` referenced as `${KICAD_SETUP_LIB}/3d/...`, and commit. Every
computer that runs the installer gets them.

## Plugins to add by hand (optional)

These aren't automated because they're GUI-only or need extra system tools. All are in KiCad's
**Plugin and Content Manager** unless noted.

- **KiRi** (visual diff of a board between git commits): <https://github.com/leoheck/kiri>. Linux and macOS
  (Windows through WSL). Most useful when a script generates or edits your boards.
- **PCBWay Plug-In for KiCad**: one-click upload to a PCBWay quote. `kfab` already makes the zip, so this
  only saves a few clicks.
- **Board2Pdf**: nicer, configurable PDF plots of the board for review.
- **Impart**: imports the part zips from SnapMagic, Ultra Librarian and Mouser/DigiKey into a library.

Don't also install iBOM or KiKit from the Plugin and Content Manager, or you'll get two of each button (the
installer warns you if it finds them).

## Updating, choosing steps, uninstalling

```bash
git -C ~/kicad-setup pull && ~/kicad-setup/install.sh   # or just rerun the bootstrap line
./install.sh --only templates,libraries               # some steps
./install.sh --skip packages                           # all but some
./install.sh --dry-run                                 # show what would change
./install.sh --uninstall                               # undo everything (KiCad itself stays)
```

On Windows use `install.ps1` with the same arguments; `-SkipKiCad` never offers to install KiCad and `-Yes`
installs it without asking. Steps: `packages`, `plugins`, `templates`, `libraries`, `commands`.

The library step keeps a backup of each table it edits (`sym-lib-table.kicad-setup.bak`). It only ever adds,
replaces or removes its own *Personal* rows; a library of yours with the same name is left alone.

Installing a new KiCad version (say 10 to 11) starts with fresh settings folders: open it once, close it and
rerun the installer.

## Notes

- **The plugin buttons use KiCad's Python (SWIG) plugin system.** KiCad has deprecated it in favour of the
  IPC API and plans to remove it in a future version. It still works in KiCad 10; if a future KiCad drops it,
  the buttons go but the `kfab`, `ibom` and `kikit` commands keep working (they use `kicad-cli` and the
  `pcbnew` module), until iBOM and KiKit ship IPC versions.
- The Linux end-to-end test runs in the official `kicad/kicad:10.0` Docker image, and the Windows one installs
  KiCad from Chocolatey; see `.github/workflows/test.yml`. macOS isn't tested in CI.
- Run the unit tests with `python -m unittest discover -s tests`.

## Layout

```text
bootstrap.ps1 / bootstrap.sh    one-line setup: clone or update, then install
install.ps1 / install.sh        find (or install) KiCad, then run setup/install.py
setup/install.py                the installer steps
tools/kfab.py                   ERC + DRC + fab outputs
tools/trace_calc.py             trace / via calculator
tools/kpart.py                  LCSC parts into the Personal library
tools/kicadenv.py               finds KiCad and its folders on each OS
tools/launch.py                 runs KiKit / iBOM with the private package folder
templates/pcbway-2layer/        the project template
library/                        Personal symbols, footprints, 3D models
requirements*.txt               pinned KiKit / iBOM versions
tests/                          unit tests
```
