#!/usr/bin/env python3
"""little-mac mic receiver.

Listens on TCP for a raw PCM stream (s16le, 16 kHz, mono) sent by the
lilly sender script over Tailscale, writes each connection's audio to a
timestamped WAV in the inbox, refreshes inbox/latest.wav, and (with
--transcribe) runs the local MLX Whisper transcription on it.

Only source addresses inside the Tailscale CGNAT range 100.64.0.0/10 are
accepted. Standard library only.
"""
import argparse
import ipaddress
import shutil
import socket
import subprocess
import sys
import wave
from datetime import datetime
from pathlib import Path

TAILNET = ipaddress.ip_network("100.64.0.0/10")
ROOT = Path(__file__).resolve().parent.parent


def allowed(addr: str) -> bool:
    try:
        return ipaddress.ip_address(addr) in TAILNET
    except ValueError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=49317)
    ap.add_argument("--inbox", default=str(ROOT / "inbox"))
    ap.add_argument("--transcribe", action="store_true",
                    help="run bin/transcribe.py on each received WAV")
    ap.add_argument("--once", action="store_true",
                    help="exit after the first completed stream")
    args = ap.parse_args()

    inbox = Path(args.inbox)
    inbox.mkdir(parents=True, exist_ok=True)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen(4)
    print(f"[receiver] listening on {args.host}:{args.port} "
          f"(PCM s16le 16000 Hz mono, tailnet sources only)", flush=True)

    while True:
        conn, (src, sport) = srv.accept()
        if not allowed(src):
            print(f"[receiver] rejected non-tailnet source {src}:{sport}", flush=True)
            conn.close()
            continue
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        wav_path = inbox / f"voice-{stamp}.wav"
        frames = 0
        with conn, wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            while True:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                # keep whole 2-byte samples only; a stream that ends on an
                # odd byte drops that trailing byte rather than corrupting.
                if len(chunk) % 2:
                    chunk = chunk[:-1]
                if chunk:
                    wf.writeframesraw(chunk)
                    frames += len(chunk) // 2
        seconds = frames / 16000.0
        print(f"[receiver] {src}:{sport} -> {wav_path} ({seconds:.2f}s)", flush=True)
        if frames == 0:
            wav_path.unlink(missing_ok=True)
            print("[receiver] empty stream discarded", flush=True)
        else:
            shutil.copyfile(wav_path, inbox / "latest.wav")
            if args.transcribe:
                txt_path = wav_path.with_suffix(".txt")
                r = subprocess.run(
                    [sys.executable, str(ROOT / "bin" / "transcribe.py"),
                     str(wav_path), "--out", str(txt_path)],
                    capture_output=True, text=True)
                if r.returncode == 0:
                    print(f"[receiver] transcript: {r.stdout.strip()}", flush=True)
                else:
                    print(f"[receiver] transcribe FAILED: {r.stderr.strip()[-500:]}",
                          flush=True)
        if args.once:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
