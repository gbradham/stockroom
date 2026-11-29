#!/bin/sh
# Stockroom for macOS or Linux: KiCad itself (if it's missing, after asking), KiKit, Interactive HTML BOM, the
# PCBWay template, your Stockroom parts library and its Chrome button, and the kfab / kpart / trace-calc commands.
#
#   ./install.sh                       everything
#   ./install.sh --skip libraries      arguments go to setup/install.py (--only, --skip, --uninstall, --dry-run)
#   STOCKROOM_YES=1 ./install.sh     install KiCad without asking
#   STOCKROOM_NO_KICAD=1 ./install.sh  never offer to install KiCad
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
APP=/Applications/KiCad/KiCad.app

have() { command -v "$1" >/dev/null 2>&1; }

kicad_found() {
  if [ -n "${KICAD_ROOT:-}" ]; then
    [ -x "$KICAD_ROOT/Contents/MacOS/kicad-cli" ] || [ -x "$KICAD_ROOT/bin/kicad-cli" ]
  elif [ "$(uname)" = Darwin ]; then
    [ -x "$APP/Contents/MacOS/kicad-cli" ]
  else
    have kicad-cli
  fi
}

ask() {
  [ "${STOCKROOM_YES:-}" = 1 ] && return 0
  printf '%s [Y/n] ' "$1"
  # read from the terminal even when this script arrives through a pipe (curl ... | sh)
  if [ -r /dev/tty ]; then read -r a </dev/tty; else a=n; fi
  case "$a" in ""|y|Y|yes) return 0 ;; *) return 1 ;; esac
}

install_kicad() {
  if [ "$(uname)" = Darwin ]; then
    have brew || { echo "Install Homebrew (https://brew.sh) or KiCad from https://www.kicad.org/download/macos/"; exit 1; }
    brew install --cask kicad
    return
  fi
  if have apt-get && [ -f /etc/os-release ] && grep -qiE '^(ID|ID_LIKE)=.*(ubuntu)' /etc/os-release; then
    sudo apt-get install -y software-properties-common
    sudo add-apt-repository -y ppa:kicad/kicad-10.0-releases
    sudo apt-get update
    sudo apt-get install -y kicad python3-pip
  elif have apt-get; then
    sudo apt-get install -y kicad python3-pip   # Debian: use backports for a newer KiCad
  elif have dnf; then
    sudo dnf install -y kicad python3-pip
  elif have pacman; then
    sudo pacman -S --needed kicad python-pip
  else
    echo "Install KiCad from https://www.kicad.org/download/ and run this again."; exit 1
  fi
}

if ! kicad_found && [ "${STOCKROOM_NO_KICAD:-}" != 1 ]; then
  if ask "KiCad was not found. Install it now?"; then install_kicad; fi
fi
kicad_found || { echo "KiCad not found. Install KiCad 8 or newer (10 recommended), or set KICAD_ROOT."; exit 1; }

# any Python 3 can run the installer; it finds KiCad's own Python for the packages itself
if have python3 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 6))' 2>/dev/null; then
  PY=python3
elif [ -x "$APP/Contents/Frameworks/Python.framework/Versions/Current/bin/python3" ]; then
  PY="$APP/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
else
  echo "No Python 3 found."; exit 1
fi

exec "$PY" "$REPO/setup/install.py" "$@"
