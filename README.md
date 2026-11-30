<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.png">
    <img src="assets/logo-light.png" alt="Stockroom" width="600">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/gbradham/stockroom/actions/workflows/test.yml"><img src="https://github.com/gbradham/stockroom/actions/workflows/test.yml/badge.svg" alt="test"></a>
</p>

<p align="center">
  <img src="assets/demo.gif" alt="Click the Stockroom button on a part page, pick the library and what to store, download the KiCad zip from the model site, and the symbol, footprint, 3D model and datasheet land in your Stockroom, committed." width="880">
  <br>
  <sub><a href="assets/demo.mp4">Watch it as a video (MP4)</a> · The demo runs the real extension and helper on stand-in pages, not DigiKey's or SnapMagic's sites.</sub>
</p>

Stockroom is a KiCad setup anyone can install with one line. It gives you:

- your own **parts library** (your Stockroom, in `Documents/Stockroom`) with a **Chrome button** that adds a part's
  symbol, footprint, 3D model and datasheet from a DigiKey or Mouser page in a couple of clicks;
- KiCad itself, the plugins worth having (Interactive HTML BOM, KiKit), a PCBWay-ready project template, and
  command-line tools: `kfab` (ERC, DRC and every fab file in one go), `kpart`, `trace-calc`.

This repo is the tool. Your parts live in your own Stockroom, and can sync to a repo of your own
(`stockroom_<your username>`), never this one.

## Install on a new computer

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/gbradham/stockroom/main/bootstrap.ps1 | iex
```

**macOS / Linux**:

```bash
curl -fsSL https://raw.githubusercontent.com/gbradham/stockroom/main/bootstrap.sh | sh
```

These clone this repo into `~/stockroom` (`%USERPROFILE%\stockroom` on Windows) and run the installer.
If KiCad is missing, the installer offers to install it first (winget on Windows, Homebrew on macOS, the
official KiCad 10 PPA on Ubuntu, the distro's package elsewhere). It also asks once whether to sync your
Stockroom with a private repo of your own ([below](#syncing-your-stockroom-between-computers); press Enter to
skip). Run the same line again to update. Then
[load the Stockroom button](#setting-up-the-button) in Chrome (three clicks, once).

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
| **Stockroom** | your parts library in `Documents/Stockroom`, registered in KiCad, optionally synced through your own private repo | `setup/stockroom.py` |
| **Add to Stockroom** button | Chrome toolbar button: a DigiKey or Mouser part's symbol, footprint, 3D model and datasheet into your Stockroom (below) | `browser/extension/` + `tools/kpart_host.py` |
| **`kpart`** | the same from a terminal: imports an Ultra Librarian / SnapMagic / SamacSys zip | `tools/kpart.py` |
| **`trace-calc`** | trace width / current / voltage drop / via count calculator (below) | `tools/trace_calc.py` |
| **PCBWay template** | File > New Project > New Project from Template > *PCBWay 2-layer* | `templates/pcbway-2layer/` |

Nothing is installed into KiCad's program folder and no admin rights are needed. The Python packages go
into a private folder (`%LOCALAPPDATA%\stockroom` or `~/.local/share/stockroom`). Inside KiCad they load
*after* KiCad's own packages, so they can't break KiCad. The commands (`kfab`, `trace-calc`, `kpart`, `kikit`, `ibom`) go into `%LOCALAPPDATA%\stockroom\bin`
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
| `<name>_bom.csv` | assembly: grouped by value + footprint, DNP parts left out, MPN / Manufacturer / DigiKey / Mouser columns |
| `<name>_pos.csv` | assembly: pick-and-place, both sides, mm |
| `<name>_ibom.html` | hand assembly and bring-up: click a part, see where it goes |
| `<name>_schematic.pdf`, `<name>_board.pdf` | review |
| `<name>.step` | the 3D model with tracks and pours, for SOLIDWORKS / Fusion / FreeCAD fit checks |
| `<name>_top.png`, `<name>_bottom.png` | renders (KiCad 9+) |
| `reports/erc.json`, `reports/drc.json` | the full reports |

It exits with 1 if ERC or DRC has errors (the files are still made, so you can look), which is what makes
the CI check below fail. Needs KiCad 8 or newer.

Parts added with the Stockroom button already have `MPN`, `Manufacturer` and a `DigiKey` or `Mouser` field, so
they flow straight into the BOM. (With `--fab jlcpcb` the BOM has an `LCSC` column instead, which JLCPCB needs.)

## Stockroom: your parts library

The installer makes your Stockroom in **Documents/Stockroom** and registers it in KiCad, through the
`${STOCKROOM_LIB}` path variable:

| Folder | What | In KiCad |
|---|---|---|
| `Symbols/<Library>.kicad_sym` | symbols, with `MPN`, `Manufacturer`, `DigiKey`/`Mouser`, `Datasheet` and `Datasheet URL` fields | the symbol library called *<Library>* (*Personal* to start with) |
| `Footprints/<Library>.pretty/` | footprints, each with its 3D model linked as `${STOCKROOM_LIB}/3D Models/<model>` | the footprint library called *<Library>* |
| `3D Models/` | STEP (preferred) and WRL models: the 3D viewer and `kfab`'s STEP export use them | |
| `Datasheets/` | PDFs: press **D** on a part in the schematic to open its datasheet, offline | |

Add more libraries (*Power*, *Connectors*, …) with *New library…* in the button or `kpart --new-library`. You can
also save your own hand-drawn symbols and footprints into these libraries from KiCad's editors; link 3D models
as `${STOCKROOM_LIB}/3D Models/<file>` so they work on every computer.

Your Stockroom never goes into this public repo. Parts from Ultra Librarian, SnapMagic and SamacSys are licensed
for your own use, and datasheets are the manufacturers' copyrighted files.

### Syncing your Stockroom between computers

Create an **empty private** repo of your own named **`stockroom_<your username>`** (github.com/new, tick
*Private*, add no README), then give it to the installer when it asks, as a URL or just
`<username>/stockroom_<username>`. Or pass it directly:

```bash
curl -fsSL https://raw.githubusercontent.com/gbradham/stockroom/main/bootstrap.sh | sh -s -- --library-repo YOU/stockroom_YOU
```

On Windows: `~\stockroom\install.ps1 --library-repo YOU/stockroom_YOU`.

Keep it private: parts downloaded from Ultra Librarian, SnapMagic and SamacSys are licensed for your own use, and
datasheets are the manufacturers' copyrighted files.

The first computer pushes its Stockroom there; the others clone it (anything they already had is added in, and
their old folder is kept as a backup). After that, tick *Commit* and *Push* in the button (or
`kpart … --push`) to send new parts, and rerun the installer, or `git -C ~/Documents/Stockroom pull`, to get
them on another computer. Git on each computer must be able to sign in to the repo: GitHub Desktop,
`gh auth login`, or an SSH key all work.

Without a sync repo the Stockroom is still a local git repo, so *Commit* keeps a history; *Push* is greyed out.

## Add to Stockroom: a toolbar button for DigiKey and Mouser

On a DigiKey or Mouser product page, click the **Stockroom** button in Chrome's toolbar:

1. The popup reads the part off the page (MPN, manufacturer, DigiKey/Mouser part number, datasheet link).
   Check it; everything is editable, and it works on any page if you type the part in.
2. Pick the **library** (*Personal*, any other, or *New library…*, which creates one and registers it in
   KiCad) and what to **store**: symbol, footprint, 3D model, datasheet.
3. Pick where the models come from: **Ultra Librarian**, **SnapMagic** or **SamacSys**. If the page links to
   one, it's marked *on this page* and preselected.
4. Click **Get models**. That site opens on the part, where you're already logged in (log in to each site once,
   normally; the extension never sees your password). Click its download button and choose the KiCad
   format. When the download finishes, the part is filed into your Stockroom, committed if you ticked
   *Commit* (and pushed if you ticked *Push*), and the toolbar icon shows ✓ with a notification.

Already downloaded the zip? Open *Already downloaded the zip?* in the popup and pick it. Tick only
*Datasheet* to just save the datasheet for a part you already have.

In KiCad, the part is in the library you picked, under its MPN (search the MPN, manufacturer or DigiKey/Mouser
number). Restart KiCad after creating a new library.

A part already in the library is kept unless you tick *Replace existing*, so your own fixes survive. Check
pin 1, the pads and the pinout of a new part against its datasheet before ordering a board.

### Setting up the button

Once per computer, after the installer has run:

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and choose `browser/extension` in this repo (`~/stockroom/browser/extension`).
3. Pin it: the puzzle-piece icon in the toolbar, then the pin next to *Stockroom*.

It updates with `git pull` (then click the reload arrow on its card in `chrome://extensions`). Edge, Brave,
Arc and Chromium work the same way. If the popup says the helper isn't installed, rerun the installer and
restart the browser. The helper logs to `~/.local/share/stockroom/host.log`
(`%LOCALAPPDATA%\stockroom\host.log` on Windows).

## kpart: the same from a terminal

```bash
kpart ~/Downloads/ul_RP2040.zip                      # into your Stockroom's Personal library
kpart part.zip --library Power --commit              # another library; commit (--push to sync it)
kpart part.zip --mpn RP2040 --manufacturer "Raspberry Pi" --datasheet https://example.com/rp2040.pdf
kpart part.zip --no-model --overwrite                # leave something out; replace what's there
kpart --list                                         # libraries and their parts
kpart --new-library Power                            # a new library, registered in KiCad
kpart --datasheets                                   # download datasheets missing on this computer
kpart --init                                         # create the Stockroom (the installer does this)
kpart --rename-to-mpn --commit                       # name parts imported before 30 Nov 2026 after their MPN
```

Parts are named after their MPN (vendor zips often use their own numbers, like `1622937-1`), and the MPN,
manufacturer and distributor part number go into the symbol's keywords, so searching any of them in KiCad's
symbol chooser finds the part.

It reads the KiCad files in a zip from Ultra Librarian, SnapMagic or SamacSys, whatever folder layout they
use, prefers KiCad 6+ files over KiCad 5 ones, and brings them up to your KiCad's format with `kicad-cli`.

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

## Plugins to add by hand (optional)

These aren't automated because they're GUI-only or need extra system tools. All are in KiCad's
**Plugin and Content Manager** unless noted.

- **KiRi** (visual diff of a board between git commits): <https://github.com/leoheck/kiri>. Linux and macOS
  (Windows through WSL). Most useful when a script generates or edits your boards.
- **PCBWay Plug-In for KiCad**: one-click upload to a PCBWay quote. `kfab` already makes the zip, so this
  only saves a few clicks.
- **Board2Pdf**: nicer, configurable PDF plots of the board for review.

Don't also install iBOM or KiKit from the Plugin and Content Manager, or you'll get two of each button (the
installer warns you if it finds them).

## Updating, choosing steps, uninstalling

```bash
git -C ~/stockroom pull && ~/stockroom/install.sh   # or just rerun the bootstrap line
./install.sh --only templates,libraries               # some steps
./install.sh --skip packages                           # all but some
./install.sh --dry-run                                 # show what would change
./install.sh --library-repo URL                        # link the Stockroom to your private repo
./install.sh --uninstall                               # undo everything (KiCad and your Stockroom stay)
```

On Windows use `install.ps1` with the same arguments; `-SkipKiCad` never offers to install KiCad and `-Yes`
installs it without asking. Steps: `packages`, `plugins`, `templates`, `libraries`, `commands`, `browser`.

The library step keeps a backup of each table it edits (`sym-lib-table.stockroom.bak`). It only ever adds,
replaces or removes the rows it made for your Stockroom's libraries; a library of yours with the same name is
left alone.

**Coming from kicad-setup?** This tool used to be called kicad-setup. Run the bootstrap line above: it installs
Stockroom, moves your parts and settings over (`${KICAD_SETUP_LIB}` becomes `${STOCKROOM_LIB}`, and parts from
`library/` or `Documents/Add to KiCad` move into the Stockroom), and removes the old helper, plugin folder and
settings. Then delete `~/kicad-setup` and, in `chrome://extensions`, remove the old extension and load
`~/stockroom/browser/extension`.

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
setup/stockroom.py              creates, migrates and syncs the Stockroom
tools/kfab.py                   ERC + DRC + fab outputs
tools/trace_calc.py             trace / via calculator
tools/kpart.py                  vendor zips and datasheets into a library
tools/kpart_host.py             the local helper the Chrome extension talks to
browser/extension/              the Add to Stockroom Chrome extension
tools/kicadenv.py               finds KiCad and its folders on each OS
tools/launch.py                 runs KiKit / iBOM with the private package folder
templates/pcbway-2layer/        the project template
requirements*.txt               pinned KiKit / iBOM versions
tests/                          unit tests, vendor-zip fixtures, the extension's end-to-end test
```

## The demo

`assets/demo.gif` and `assets/demo.mp4` are made from the real extension and helper: `node docs/demo/capture.js`
drives them through the flow on the stand-in pages in `docs/demo/pages` and screenshots each step, then
`python3 docs/demo/compose.py` adds the browser frame, cursor and captions and encodes them (needs ffmpeg and
the Inter font). Copy `docs/demo/out/demo.*` to `assets/` after.
