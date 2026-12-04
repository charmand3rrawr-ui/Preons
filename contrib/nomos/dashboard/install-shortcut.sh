#!/bin/sh
# Adds "Nomos Network Watch" to the Linux applications menu (and the desktop, if there is one).
HERE=$(cd "$(dirname "$0")" && pwd)
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
FILE="$APPS/start-network-watch.desktop"
cat > "$FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Nomos Network Watch
Comment=Nomos, in honor of Themis
Exec=sh "$HERE/start-network-watch.sh"
Icon=$HERE/ui/img/logo.svg
Terminal=true
Categories=Finance;Network;
DESKTOP
chmod +x "$FILE"
[ -d "$HOME/Desktop" ] && cp "$FILE" "$HOME/Desktop/" && chmod +x "$HOME/Desktop/start-network-watch.desktop"
echo "Added Nomos Network Watch to your applications menu."
