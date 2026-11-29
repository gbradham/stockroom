#!/bin/sh
# One-line setup for a new macOS or Linux computer:
#
#   curl -fsSL https://raw.githubusercontent.com/gbradham/stockroom/main/bootstrap.sh | sh
#
# Clones (or updates) this repo into ~/stockroom, then runs install.sh. Run it again later to update.
set -eu
URL=https://github.com/gbradham/stockroom.git
DEST=${STOCKROOM_DIR:-$HOME/stockroom}

command -v git >/dev/null 2>&1 || { echo "Install git first (macOS: xcode-select --install)."; exit 1; }
if [ -d "$DEST/.git" ]; then
  git -C "$DEST" pull --ff-only
else
  git clone "$URL" "$DEST"
fi
exec sh "$DEST/install.sh" "$@"
