#!/bin/bash
# Start the little-mac mic receiver in the foreground, transcribing each
# received stream with MLX Whisper. Ctrl-C to stop.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python bin/receive_mic.py --transcribe "$@"
