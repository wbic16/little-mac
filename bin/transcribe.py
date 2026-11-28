#!/usr/bin/env python3
"""Transcribe a 16 kHz mono WAV with MLX Whisper on little-mac.

Reads the WAV with the standard library and hands the samples to
mlx_whisper directly, so no ffmpeg installation is required for the
receiver's own format. Default model: the locally downloaded
mlx-community/whisper-base.en-mlx (OpenAI whisper base.en, MLX build).
"""
import argparse
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = ROOT / "models" / "whisper-base.en-mlx"


def load_wav_16k_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
            raise ValueError(
                f"expected mono s16 16000 Hz WAV, got ch={wf.getnchannels()} "
                f"sw={wf.getsampwidth()} rate={wf.getframerate()}")
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wav")
    ap.add_argument("--model", default=str(DEFAULT_MODEL))
    ap.add_argument("--out", help="also write the transcript to this file")
    args = ap.parse_args()

    import mlx_whisper  # imported late so --help stays fast

    audio = load_wav_16k_mono(Path(args.wav))
    result = mlx_whisper.transcribe(
        audio, path_or_hf_repo=args.model, language="en", verbose=False)
    text = result["text"].strip()
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
