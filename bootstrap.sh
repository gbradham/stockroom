#!/bin/sh
# One-line setup for a new macOS or Linux computer:
#
#   curl -fsSL https://raw.githubusercontent.com/gbradham/kicad-setup/main/bootstrap.sh | sh
#
# Clones (or updates) this repo into ~/kicad-setup, then runs install.sh. Run it again later to update.
set -eu
URL=https://github.com/gbradham/kicad-setup.git
DEST=${KICAD_SETUP_DIR:-$HOME/kicad-setup}

command -v git >/dev/null 2>&1 || { echo "Install git first (macOS: xcode-select --install)."; exit 1; }
if [ -d "$DEST/.git" ]; then
  git -C "$DEST" pull --ff-only
else
  git clone "$URL" "$DEST"
fi
exec sh "$DEST/install.sh" "$@"
