#!/usr/bin/env python3
"""Test client: stream a 16 kHz mono s16 WAV's PCM payload over TCP to
the receiver, exactly as the lilly sender does (raw s16le, no header).
Used to prove the network + receiver + STT legs without a live mic.
"""
import argparse
import socket
import wave


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wav")
    ap.add_argument("--host", default="100.93.222.125")  # little-mac, tailnet
    ap.add_argument("--port", type=int, default=49317)
    args = ap.parse_args()

    with wave.open(args.wav, "rb") as wf:
        assert (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) == (1, 2, 16000), \
            "WAV must be mono s16 16000 Hz"
        payload = wf.readframes(wf.getnframes())

    with socket.create_connection((args.host, args.port), timeout=15) as s:
        s.sendall(payload)
    print(f"sent {len(payload)} bytes ({len(payload) / 2 / 16000:.2f}s) "
          f"to {args.host}:{args.port}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
