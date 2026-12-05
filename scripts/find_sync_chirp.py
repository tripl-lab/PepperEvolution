#!/usr/bin/env python3
"""
Line an external camera's recording up with a session (#39): find Pepper's sync chirps in the camera's audio.

With ``SYNC_CHIRP=true`` the host plays a short rising sweep from Pepper's speaker at the start and end of a recorded
session and writes its host time to ``events.jsonl`` (``sync_chirp``). This script finds the sweeps in the camera's
audio and prints, for each, the wall-clock time of the camera's t=0; the start and end chirps together also give the
camera clock's drift over the session.

    python scripts/find_sync_chirp.py results/sessions/<session> gopro/GX010070.WAV [gopro/GX020070.WAV ...]

Several files are taken as one recording, in the order given (a camera splits long recordings). Audio stays on this
machine; only times are printed.
"""

import argparse
import json
import math
import os
import sys
import wave
from datetime import datetime

import numpy as np

# Kept equal to robot_bridge/pepper_bridge.py (tested): the bridge cannot be imported without NAOqi
CHIRP_SECONDS = 0.6
CHIRP_FROM, CHIRP_TO = 800.0, 4000.0
RATE = 16000


def chirp(rate: int = RATE) -> np.ndarray:
    n = int(CHIRP_SECONDS * rate)
    t = np.arange(n) / rate
    k = (CHIRP_TO - CHIRP_FROM) / CHIRP_SECONDS
    fade = int(0.01 * rate)
    i = np.arange(n)
    gain = np.minimum(1.0, np.minimum(i / fade, (n - 1 - i) / fade))
    return gain * np.sin(2 * math.pi * (CHIRP_FROM * t + 0.5 * k * t * t))


def read_mono(path: str) -> np.ndarray:
    with wave.open(path) as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype={2: "<i2", 4: "<i4"}[width]).astype(np.float32)
    data = data.reshape(-1, channels).mean(axis=1)
    if rate != RATE:
        data = resample(data, rate)
    return data


def resample(data: np.ndarray, rate: int) -> np.ndarray:
    """To RATE: a windowed-sinc low-pass below the new Nyquist, then sampling (numpy only)."""
    cutoff = 0.45 * RATE / rate  # of the old rate
    taps = np.arange(-64, 65)
    kernel = np.sinc(2 * cutoff * taps) * np.hamming(len(taps))
    data = np.convolve(data, kernel / kernel.sum(), mode="same")
    if rate % RATE == 0:
        return data[:: rate // RATE]
    positions = np.arange(0, len(data) - 1, rate / RATE)
    return np.interp(positions, np.arange(len(data)), data)


def _fftconvolve(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """'valid' convolution through the FFT (numpy only)."""
    n = len(a) + len(b) - 1
    size = 1 << (n - 1).bit_length()
    full = np.fft.irfft(np.fft.rfft(a, size) * np.fft.rfft(b, size), size)[:n]
    return full[len(b) - 1 : len(a)]


def find(audio: np.ndarray, template: np.ndarray, count: int):
    """The ``count`` strongest matches (sample index, strength relative to the median), at least 5 s apart."""
    corr = _fftconvolve(audio, template[::-1])
    energy = np.sqrt(np.maximum(_fftconvolve(audio**2, np.ones(len(template))), 0.0)) + 1e-9
    score = np.abs(corr) / energy  # normalised, so loud speech does not win over a quieter chirp
    floor = float(np.median(score)) + 1e-9
    picks = []
    order = np.argsort(score)[::-1]
    for k in order:
        if all(abs(int(k) - p) > 5 * RATE for p, _ in picks):
            picks.append((int(k), float(score[k]) / floor))
        if len(picks) == count:
            break
    return sorted(picks)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("audio", nargs="+")
    args = ap.parse_args()
    events = [json.loads(line) for line in open(os.path.join(args.session, "events.jsonl"))]
    chirps = [e for e in events if e.get("kind") == "sync_chirp" and e.get("played")]
    if not chirps:
        sys.exit("No played sync_chirp in events.jsonl (SYNC_CHIRP off, or an older bridge).")
    audio = np.concatenate([read_mono(p) for p in args.audio])
    matches = find(audio, chirp(), len(chirps))
    print(f"camera audio: {len(audio) / RATE:.1f} s; chirps logged: {len(chirps)}")
    zeros = []
    for event, (index, strength) in zip(chirps, matches):
        at = index / RATE
        zero = float(event["chirp_epoch"]) - at
        zeros.append(zero)
        print(
            f"{event['when']:5s} chirp at camera {at:8.2f} s (strength {strength:.0f}x median, "
            f"host ±{event.get('uncertainty_s')} s): camera t=0 is {datetime.fromtimestamp(zero).isoformat()}"
        )
    if len(zeros) == 2:
        print(f"drift over the session: {(zeros[1] - zeros[0]) * 1000:+.0f} ms")


if __name__ == "__main__":
    main()
