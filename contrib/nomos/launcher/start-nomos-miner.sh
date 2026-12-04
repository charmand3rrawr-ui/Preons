#!/bin/sh
# Start Nomos Miner. Run ./install-shortcut.sh once to add it to your applications menu.
cd "$(dirname "$0")" || exit 1
exec python3 nomos_launcher.py "$@"
