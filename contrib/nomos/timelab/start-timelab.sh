#!/bin/sh
# Start the Nomos Time Lab: a private Nomos network with a sped-up clock.
# Uses the nomosd you built in src/ (or on PATH); see README.md for Docker.
cd "$(dirname "$0")" || exit 1
exec python3 timelab.py "$@"
