#!/usr/bin/env python3
"""
Makes game/music/demo.wav: an original 120 BPM backing track for charts/demo.txt
(drums, bass, chords and a pentatonic melody, all synthesized - no copyright issue).

Timing matches the chart: beats every 0.5 s from t = 0, bar 1 starts at 3.0 s
(= "# lead_in: 3.0"), 16 bars, then a final chord.

    python make_demo_music.py          (needs numpy)
    ffmpeg -i music/demo.wav -q:a 5 music/demo.ogg     (optional, smaller file)
"""
import os
import wave

import numpy as np

SR = 44100
BPM = 120
BEAT = 60 / BPM
LEAD = 3.0                 # bar 1
BARS = 16
TOTAL = LEAD + BARS * 4 * BEAT + 4.0

out = np.zeros(int(TOTAL * SR) + SR)
rng = np.random.default_rng(1)


def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def add(t0, x, gain=1.0):
    i = int(t0 * SR)
    j = min(len(out), i + len(x))
    out[i:j] += gain * x[: j - i]


def env(n, a=0.005, d=0.2):
    t = np.arange(n) / SR
    e = np.minimum(1.0, t / a) * np.exp(-t / d)
    return e


def kick():
    t = np.arange(int(0.25 * SR)) / SR
    f = 50 + 90 * np.exp(-t * 35)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 14)


def taiko():                      # deep drum on the first beat of a bar
    t = np.arange(int(0.6 * SR)) / SR
    f = 60 + 40 * np.exp(-t * 20)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6)
    hit = rng.uniform(-1, 1, len(t)) * np.exp(-t * 80) * 0.3
    return body + hit


def snare():
    t = np.arange(int(0.18 * SR)) / SR
    n = rng.uniform(-1, 1, len(t))
    n = n - np.concatenate([[0], n[:-1]]) * 0.6          # brighter
    return (0.7 * n + 0.4 * np.sin(2 * np.pi * 190 * t)) * np.exp(-t * 22)


def hat(open_=False):
    t = np.arange(int((0.12 if open_ else 0.04) * SR)) / SR
    n = rng.uniform(-1, 1, len(t))
    n = n - np.concatenate([[0], n[:-1]])
    return n * np.exp(-t * (25 if open_ else 90))


def block():                      # woodblock for the count-in
    t = np.arange(int(0.08 * SR)) / SR
    return np.sin(2 * np.pi * 1200 * t) * np.exp(-t * 60)


def bass(n, dur):
    t = np.arange(int(dur * SR)) / SR
    f = midi(n)
    x = sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3))
    return x * env(len(t), 0.005, 0.25)


def pad(notes, dur):
    t = np.arange(int(dur * SR)) / SR
    x = sum(np.sin(2 * np.pi * midi(n) * t) + 0.3 * np.sin(2 * np.pi * midi(n) * 2 * t) for n in notes)
    a = np.minimum(1.0, t / 0.3) * np.minimum(1.0, (dur - t) / 0.3)
    return x * a / len(notes)


def flute(n, dur):
    t = np.arange(int(dur * SR)) / SR
    f = midi(n) * (1 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.minimum(1, t / 0.15))
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.1 * np.sin(3 * ph)
    breath = rng.uniform(-1, 1, len(t)) * 0.03
    a = np.minimum(1.0, t / 0.03) * np.minimum(1.0, np.maximum(0, dur - t) / 0.05)
    return (x + breath) * a


# ---- arrangement ------------------------------------------------------------
CHORDS = [(48, (60, 64, 67)), (45, (57, 60, 64)), (41, (57, 60, 65)), (43, (55, 59, 62))]   # C Am F G
A1 = [76, None, 79, None, 81, 79, 76, None]
A2 = [74, None, 72, None, 74, 76, None, None]
B1 = [79, None, 81, None, 84, 81, 79, None]
B2 = [76, 79, 76, 74, 72, None, None, None]
MELODY = [None] * 4 + [A1, A2, B1, B2] + [A1, A2, B1, B2] + [B1, B2, A1, A2]

for k in range(2, 6):                                   # count-in: 4 woodblocks
    add(k * BEAT, block(), 0.5)

for b in range(BARS):
    t0 = LEAD + b * 4 * BEAT
    root, chord = CHORDS[b % 4]
    busy = b >= 8
    add(t0, taiko(), 0.8)
    for beat in range(4):
        tb = t0 + beat * BEAT
        if beat in (0, 2) or (b >= 12):
            add(tb, kick(), 0.8)
        if beat in (1, 3):
            add(tb, snare(), 0.35)
        for e in range(2):
            add(tb + e * BEAT / 2, hat(open_=(e == 1 and busy)), 0.12)
    for e, n in enumerate([root, root, root + 7, root, root + 12, root, root + 7, root]):
        add(t0 + e * BEAT / 2, bass(n - 12 if e % 2 == 0 else n - 12, BEAT / 2 * 0.95), 0.32)
    add(t0, pad(chord, 4 * BEAT), 0.18)
    mel = MELODY[b]
    if mel:
        for e, n in enumerate(mel):
            if n is None:
                continue
            ln = 1
            while e + ln < 8 and mel[e + ln] is None and ln < 2:
                ln += 1
            add(t0 + e * BEAT / 2, flute(n, ln * BEAT / 2 * 0.95), 0.22)
            if busy:
                add(t0 + e * BEAT / 2, flute(n - 12, ln * BEAT / 2 * 0.95), 0.10)

t_end = LEAD + BARS * 4 * BEAT                          # final hit and chord
add(t_end, taiko(), 1.0)
add(t_end, kick(), 0.8)
add(t_end, pad((60, 64, 67, 72), 3.0), 0.3)
add(t_end, bass(36, 2.0), 0.4)
add(t_end, flute(84, 1.5), 0.2)

out = out[: int(TOTAL * SR)]
out = np.tanh(1.2 * out / (np.max(np.abs(out)) + 1e-9)) * 0.85    # gentle limiter
pcm = (out * 32767).astype(np.int16)

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "music", "demo.wav")
os.makedirs(os.path.dirname(path), exist_ok=True)
with wave.open(path, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes(pcm.tobytes())
print("wrote", path, f"{TOTAL:.1f} s")
