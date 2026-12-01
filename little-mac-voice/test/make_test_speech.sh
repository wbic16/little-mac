#!/bin/bash
# Generate the spoken test sentence on little-mac itself with the macOS
# `say` voice, converted to the receiver's format (mono s16 16 kHz WAV)
# with afconvert. No microphone involved: this proves the stream and STT
# legs with real speech audio.
set -euo pipefail
SENTENCE="${1:-The quick brown fox jumps over the lazy dog, and the little mac hears every word.}"
OUT="${2:-/tmp/little-mac-voice-test.wav}"
say -o /tmp/little-mac-voice-test.aiff "$SENTENCE"
afconvert -f WAVE -d LEI16@16000 -c 1 /tmp/little-mac-voice-test.aiff "$OUT"
echo "wrote $OUT"
