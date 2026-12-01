# little-mac-voice — route lilly's mic to little-mac

Will's direction (2026-11-28): little-mac (Mac mini, M6) has no microphone
and no STT software, but lilly (his Lenovo laptop) has a built-in mic —
so route the mic from the laptop.

## Design

```
lilly (Windows)                                   little-mac (macOS, M6)
┌─────────────────────────────┐   Tailscale TCP   ┌──────────────────────────────┐
│ send-mic.ps1                │   100.93.222.125  │ bin/receive_mic.py           │
│ ffmpeg -f dshow (mic)       │ ─── :49317 ─────▶ │ raw PCM in → inbox/*.wav     │
│ -ac 1 -ar 16000 -f s16le    │   s16le PCM       │ bin/transcribe.py            │
└─────────────────────────────┘   16 kHz mono     │ MLX Whisper base.en → *.txt  │
                                                  └──────────────────────────────┘
```

- **Protocol:** one TCP connection per utterance/session; the payload is
  headerless PCM s16le, 16 kHz, mono — exactly Whisper's input format, so
  the receiver needs no decoder. The connection closing ends the take.
- **Receiver safety:** sources are accepted only from the Tailscale CGNAT
  range 100.64.0.0/10. Each take lands in `~/little-mac-voice/inbox/` as
  `voice-<timestamp>.wav` + a sibling `.txt` transcript; `latest.wav`
  always mirrors the newest take.
- **STT:** MLX Whisper (`mlx-whisper` 0.4.3) in a uv-managed Python 3.13
  venv — a standalone CPython, so the un-agreed Xcode license (which
  blocks `/usr/bin/python3`) does not gate it. Model:
  `mlx-community/whisper-base.en-mlx` (OpenAI whisper **base.en**, MLX
  build, 137 MB), stored under `~/little-mac-voice/models/`. The
  transcribe wrapper reads WAV via the standard library, so no ffmpeg is
  needed on the Mac.

## State (2026-11-28, EE ~1241)

- **little-mac leg: VERIFIED end to end.** mlx-whisper installed, model
  downloaded, receiver running (PID logged in `logs/receiver.log`).
  A spoken test sentence was synthesized on little-mac (`say`), streamed
  from a remote tailnet node through the actual receiver, written to WAV
  and transcribed exactly: *"the quick brown fox jumps over the lazy dog,
  and the little Mac hears every word."*
- **lilly leg: STAGED, mic not yet sounded.** The sender script sits on
  lilly's own disk at `C:\agentic\little-mac-voice\send-mic.ps1`
  (SHA-256 b2ab80eb…). Windows SSH on lilly answers but does not accept
  this VM's key for the Windows account, and the neon WSL container has
  no Windows interop, so the mic's DirectShow device name could not be
  enumerated remotely. The script auto-detects the first audio device
  when run.

## Will's remaining steps (on lilly, PowerShell)

```powershell
cd C:\agentic\little-mac-voice
.\send-mic.ps1 -ListDevices
.\send-mic.ps1 -InstallFfmpeg   # only if the list command says ffmpeg is missing
.\send-mic.ps1
```

Then speak. Each take appears on little-mac in
`~/little-mac-voice/inbox/` as WAV + transcript. Stop the sender with
Ctrl-C.

Not needed anymore: `sudo xcodebuild -license accept` — the uv standalone
Python route bypasses the license gate entirely for this stack. (It would
still unblock the system `python3`, but nothing here needs it.)

## Files

- `windows/send-mic.ps1` — lilly sender (ffmpeg DirectShow → TCP PCM).
- `bin/receive_mic.py` — little-mac receiver (stdlib only).
- `bin/transcribe.py` — MLX Whisper wrapper (WAV in, text out).
- `bin/start_receiver.sh` — foreground receiver launcher.
- `test/stream_wav.py` — stream a WAV's PCM to the receiver (proof tool).
- `test/make_test_speech.sh` — synthesize the spoken test sentence (macOS `say`).

Receiver control on little-mac: it runs detached via nohup;
`pkill -f receive_mic.py` stops it, `bin/start_receiver.sh` restarts it
in the foreground.
