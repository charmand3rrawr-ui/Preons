#!/bin/sh
# Start Nomos Network Watch. Run ./install-shortcut.sh once to add it to your applications menu.
cd "$(dirname "$0")" || exit 1
exec python3 nomos_dashboard.py "$@"
