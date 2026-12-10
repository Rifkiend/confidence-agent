#!/bin/sh
# Start the control panel (web dashboard) for the confidence-gated agent.
# Opens at http://127.0.0.1:8765 — localhost only, no network needed.
# Needs Python 3 only, no extra packages.
cd "$(dirname "$0")"
exec python3 dashboard.py "$@"

# Prefer the command line instead? Run the demo flow without the panel:
#   python3 main.py --auto-review
