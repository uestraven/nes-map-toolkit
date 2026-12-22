#!/usr/bin/env python3
"""A rights-cleared local test sound for the Studio playtest preview.

    python3 tools/make_test_sound.py path/to/project/audio/preview-loop.wav

WHY THIS EXISTS. MAP-5-R1 asks for per-map preview music and for "a
rights-cleared local test sound" to try it with. Shipping someone else's audio
would be a licence question nobody needs, and silence proves nothing. So the
toolkit SYNTHESISES one: a short, deliberately plain loop written here, in
arithmetic, from nothing. There is no sample, no recording and no third-party
material in it, and the file it writes is a preview asset -- the compiler never
reads it and no audio reaches a ROM.

WHAT IT SOUNDS LIKE. Four square-wave notes at 50% duty, the sort of thing the
hardware it is standing in for would actually play, with a short decay on each
note so the loop point is silent and cannot click. Mono, 22,050 Hz, 16-bit --
small enough to live in a sample project.
"""

from __future__ import annotations

import argparse
import math
import pathlib
import struct
import sys

RATE = 22050
#: One bar of a plain minor arpeggio, in hertz. A, C, E, A.
NOTES = (220.0, 261.63, 329.63, 440.0)
NOTE_MS = 200
AMPLITUDE = 0.22          # quiet on purpose: this plays under an editor


def samples(notes=NOTES, note_ms=NOTE_MS, rate=RATE):
    """The waveform, as signed 16-bit integers."""
    out = []
    span = int(rate * note_ms / 1000)
    for freq in notes:
        period = rate / freq
        for i in range(span):
            # A square wave: the first half of each period high, the rest low.
            high = (i % period) < (period / 2)
            # A linear decay to silence, so every note ends where the next one
            # begins and the loop point cannot click.
            decay = 1.0 - (i / span)
            value = (1.0 if high else -1.0) * AMPLITUDE * decay * decay
            out.append(int(max(-1.0, min(1.0, value)) * 32767))
    return out


def write_wav(path, notes=NOTES, note_ms=NOTE_MS, rate=RATE) -> pathlib.Path:
    """Write a mono 16-bit PCM WAV. No dependencies, no `wave` module quirks."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = samples(notes, note_ms, rate)
    body = struct.pack(f"<{len(data)}h", *data)
    header = b"".join((
        b"RIFF", struct.pack("<I", 36 + len(body)), b"WAVE",
        b"fmt ", struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16),
        b"data", struct.pack("<I", len(body)),
    ))
    path.write_bytes(header + body)
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", help="where to write the .wav")
    a = ap.parse_args()
    p = write_wav(a.out)
    print(f"{p}  {p.stat().st_size} bytes, "
          f"{len(NOTES) * NOTE_MS}ms, {RATE}Hz mono 16-bit")
    print("A preview asset. The compiler never reads it; no audio ships in a "
          "ROM.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
