#!/bin/sh
# Adds "Nomos Miner" to the Linux applications menu (and the desktop, if there is one).
HERE=$(cd "$(dirname "$0")" && pwd)
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
FILE="$APPS/start-nomos-miner.desktop"
cat > "$FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Nomos Miner
Comment=Nomos, in honor of Themis
Exec=sh "$HERE/start-nomos-miner.sh"
Icon=$HERE/ui/img/logo.svg
Terminal=true
Categories=Finance;Network;
DESKTOP
chmod +x "$FILE"
[ -d "$HOME/Desktop" ] && cp "$FILE" "$HOME/Desktop/" && chmod +x "$HOME/Desktop/start-nomos-miner.desktop"
echo "Added Nomos Miner to your applications menu."
