#!/bin/bash
# Double-click in Finder to start Nomos Miner.
cd "$(dirname "$0")" || exit 1
exec python3 nomos_launcher.py "$@"
