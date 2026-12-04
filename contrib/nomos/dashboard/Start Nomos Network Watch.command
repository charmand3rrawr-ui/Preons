#!/bin/bash
# Double-click in Finder to start Nomos Network Watch.
cd "$(dirname "$0")" || exit 1
exec python3 nomos_dashboard.py "$@"
