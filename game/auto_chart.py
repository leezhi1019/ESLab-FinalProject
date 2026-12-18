#!/usr/bin/env python3
"""
AirTaiko - make a chart from a music file automatically.

    python auto_chart.py music/song2.mp3 --title "小妹別慌"
    python auto_chart.py music/song.mp3 --title "Song" --start 2:55 --end 4:25 --level easy
    python auto_chart.py music/x.mp3 --title "X" --density 2.6 --sixteenths 40
    python auto_chart.py music/song2.mp3 --title "小妹別慌" --follow vocals    # notes on the singing

What it does (needs numpy and ffmpeg):
  1. finds the tempo (BPM) and where the beats are, from the drum hits in the music,
  2. cuts --start .. --end (default: the whole song) into music/<name>_cut.ogg with
     a short fade in / out,
  3. puts notes where the music has strong hits, on an eighth-note grid:
     the strongest hits first until the wanted density is reached;
     low (kick) hits -> DON, high (snare / hi-hat) hits -> KA, ~55 % DON,
     big notes on the 4 strongest first beats of a bar, a big DON at the end,
  4. --sixteenths N adds N two-note bursts (sixteenth notes) next to existing
     notes where the music has a hit there (at most 2 per bar),
  5. writes charts/<name>.txt. Edit it by hand afterwards if you like.

Levels: easy = 1.5 notes/s, max 3 eighths in a row, no sixteenths
        hard = 2.3 notes/s, max 4 in a row, 28 sixteenth bursts
"""
import argparse
import math
import os
import re
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SR, HOP, NFFT = 22050, 256, 2048
FPS = SR / HOP

LEVELS = {"easy": (1.5, 3, 0), "hard": (2.3, 4, 28)}


def seconds(s):
    if s is None:
        return None
    if ":" in s:
        m, x = s.split(":")
        return int(m) * 60 + float(x)
    return float(s)


def decode(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(float) / 32768


def _median_filter(a, k, axis):
    """Median over k neighbours along one axis (numpy only, in chunks to save memory)."""
    pad = [(0, 0), (0, 0)]
    pad[axis] = (k // 2, k // 2)
    ap = np.pad(a, pad, mode="edge")
    out = np.empty_like(a)
    step = 400
    if axis == 0:
        for s0 in range(0, a.shape[0], step):
            w = np.lib.stride_tricks.sliding_window_view(ap[s0:s0 + step + k - 1], k, axis=0)
            out[s0:s0 + step] = np.median(w, axis=-1)
    else:
        for s0 in range(0, a.shape[0], step):
            w = np.lib.stride_tricks.sliding_window_view(ap[s0:s0 + step], k, axis=1)
            out[s0:s0 + step] = np.median(w, axis=-1)
    return out


def features(x):
    """Drum-hit strength per frame (2026-12-15: notes go on the DRUMS, not on singing
    or guitar). Harmonic / percussive separation: a drum hit is short in time and wide
    in frequency, a sung or played note is long in time and narrow in frequency, so
    median filters along time and along frequency tell them apart (HPSS, FitzGerald 2010).
    Returns drum onset strength (all, kick 40-150 Hz, snare 150-400 Hz + 1.5-5 kHz,
    cymbals 6-11 kHz)."""
    pad = np.concatenate([np.zeros(NFFT // 2), x, np.zeros(NFFT)])
    frames = np.lib.stride_tricks.sliding_window_view(pad, NFFT)[::HOP][: len(x) // HOP + 1] * np.hanning(NFFT)
    S = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
    fr = np.fft.rfftfreq(NFFT, 1 / SR)
    harm = _median_filter(S, 17, axis=0)              # smooth in time  -> sustained notes
    perc = _median_filter(S, 17, axis=1)              # smooth in freq  -> drum hits
    mask = perc ** 2 / (perc ** 2 + harm ** 2 + 1e-12)
    P = np.log1p(100 * S * mask)
    flux = np.maximum(0, np.diff(P, axis=0))
    flux = np.vstack([np.zeros(flux.shape[1]), flux])

    def band(*ranges):
        m = np.zeros(len(fr), bool)
        for lo, hi in ranges:
            m |= (fr >= lo) & (fr < hi)
        b = flux[:, m].sum(1) / m.sum()
        return np.maximum(0, b - np.convolve(b, np.ones(43) / 43, "same"))

    return {"all": band((40, 11000)), "kick": band((40, 150)),
            "snare": band((150, 400), (1500, 5000)), "cymbal": band((6000, 11000))}


def drum_peaks(on):
    """Frames where a drum hit starts: local maximum (+-50 ms) clearly above the local level."""
    k = 4
    padded = np.pad(on, k, mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(padded, 2 * k + 1)
    is_max = on >= win.max(1)
    local = np.convolve(on, np.ones(86) / 86, "same")             # ~1 s
    return is_max & (on > 1.5 * local) & (on > np.percentile(on, 60))


def at(sig, t, w=1):
    i = int(round(t * FPS))
    if i < 0 or i >= len(sig):
        return 0.0
    return float(sig[max(0, i - w): i + w + 1].max())


def find_tempo(on, lo_t, hi_t):
    """-> (bpm, phase [s]) on the grid that best matches the hits between lo_t and hi_t."""
    seg = on[int(lo_t * FPS): int(hi_t * FPS)]
    ac = np.correlate(seg, seg, "full")[len(seg) - 1:]
    best = (0, 120)
    for bpm in np.arange(70, 181, 0.25):
        lag = 60 / bpm * FPS
        sc = 0
        for mlt in (1, 2, 4):
            L = lag * mlt
            i = int(L)
            if i + 1 >= len(ac):
                continue
            sc += (ac[i] * (i + 1 - L) + ac[i + 1] * (L - i)) / mlt
        if sc > best[0]:
            best = (sc, bpm)
    bpm0 = best[1]
    while bpm0 < 85:
        bpm0 *= 2
    while bpm0 > 175:
        bpm0 /= 2

    def comb(bpm, ph):
        beat = 60 / bpm
        ts = np.arange(ph + math.ceil((lo_t - ph) / beat) * beat, hi_t, beat)
        idx = np.round(ts * FPS).astype(int)
        idx = idx[(idx > 0) & (idx < len(on) - 1)]
        return np.maximum.reduce([on[idx - 1], on[idx], on[idx + 1]]).mean()

    best = (0, bpm0, 0)
    for bpm in np.arange(bpm0 - 1.0, bpm0 + 1.0, 0.02):
        beat = 60 / bpm
        for ph in np.arange(0, beat, 0.005):
            sc = comb(bpm, ph)
            if sc > best[0]:
                best = (sc, bpm, ph)
    _, bpm, ph = best
    if abs(bpm - round(bpm)) < 0.15:                 # most songs have a whole-number tempo
        bpm = float(round(bpm))
        beat = 60 / bpm
        ph = max(((comb(bpm, p), p) for p in np.arange(0, beat, 0.005)))[1]
    return bpm, ph


def decode_stereo(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.int16).astype(float).reshape(-1, 2) / 32768
    return a[:, 0], a[:, 1]


def _stft(x):
    pad = np.concatenate([np.zeros(NFFT // 2), x, np.zeros(NFFT)])
    frames = np.lib.stride_tricks.sliding_window_view(pad, NFFT)[::HOP][: len(x) // HOP + 1] * np.hanning(NFFT)
    return np.fft.rfft(frames, axis=1)


def vocal_features(xl, xr):
    """Where the SINGER starts a syllable (2026-12-15, for 小妹別慌: the team wanted the
    notes on the vocal accents, not on the drums).
      - the voice is in the middle of the stereo picture: |mid| - |side| removes most
        instruments that are spread left / right,
      - the voice is sustained and has a pitch: keep the harmonic part (HPSS),
      - 200 Hz - 4 kHz.
    Returns (onset strength, loudness, pitch-ish centroid, vocal activity) per frame."""
    M, Sd = np.abs(_stft((xl + xr) / 2)), np.abs(_stft((xl - xr) / 2))
    V = np.maximum(M - Sd, 0).astype(np.float32)
    harm = _median_filter(V, 17, axis=0)
    perc = _median_filter(V, 17, axis=1)
    V = V * harm ** 2 / (harm ** 2 + perc ** 2 + 1e-12)
    fr = np.fft.rfftfreq(NFFT, 1 / SR)
    band = (fr >= 200) & (fr < 4000)
    Vb = V[:, band]
    L = np.log1p(100 * Vb)
    flux = np.maximum(0, np.diff(L, axis=0)).sum(1) / band.sum()
    flux = np.concatenate([[0], flux])
    flux = np.maximum(0, flux - np.convolve(flux, np.ones(43) / 43, "same"))
    loud = np.log1p(Vb.sum(1))
    low = (fr >= 150) & (fr < 1200)
    cen = (V[:, low] * fr[low]).sum(1) / (V[:, low].sum(1) + 1e-9)
    act = np.convolve(loud, np.ones(43) / 43, "same")
    active = act > np.percentile(act, 35)
    return flux, loud, cen, active


def make_chart(x, start, end, title, audio_rel, density, maxrun, n16):
    f = features(x)
    on = f["all"]
    bpm, ph = find_tempo(on, start, end)
    beat = 60 / bpm
    peaks = drum_peaks(on)

    def hit(t, sig, w=3):
        """Strength of the drum hit at time t (+-35 ms), 0 if there is none."""
        i = int(round(t * FPS))
        lo, hi = max(0, i - w), min(len(on), i + w + 1)
        if not peaks[lo:hi].any():
            return 0.0
        return float(sig[lo:hi].max())

    # which beat is "1": the snare is on beats 2 and 4
    k0 = math.ceil((start - ph) / beat)
    beats = [ph + k * beat for k in range(k0, int((end - ph) / beat))]
    back = [np.mean([hit(b, f["snare"]) for b in beats[(m + 1) % 4::4] + beats[(m + 3) % 4::4]]) for m in range(4)]
    k = k0 + int(np.argmax(back))
    while ph + k * beat < start + 2.0:               # first bar at least 2 s into the music
        k += 4
    bar0 = ph + k * beat
    nbars = int((end - 2.5 - bar0) // (4 * beat))

    # 16 positions per bar; eighths are the even ones
    s16 = beat / 4
    T = [bar0 + i * s16 for i in range(nbars * 16)]
    A = np.array([hit(t, on) for t in T])
    KI = np.array([hit(t, f["kick"]) for t in T])
    SN = np.array([hit(t, f["snare"]) for t in T])
    CY = np.array([hit(t, f["cymbal"]) for t in T])
    def norm(v):
        return v / (np.percentile(v[v > 0], 75) + 1e-9) if (v > 0).any() else v

    # 2026-12-15: in 小妹別慌 the hi-hat is loudest on the off-beats for most of the
    # song, so "strongest hit" followed the hi-hat and the notes did not feel like the
    # drums. Kick and snare carry the groove; cymbals only count 40 %.
    a = np.maximum.reduce([norm(KI), norm(SN), 0.4 * norm(CY)])
    pos = np.arange(len(T)) % 16
    eighth = pos % 2 == 0
    beat_pos = pos % 4 == 0

    # 1) eighth-note positions with a drum hit, strongest first, up to the density
    score = np.where(eighth, a * np.where(beat_pos, 1.25, 1.0), 0)
    target = int(density * nbars * 4 * beat)
    chosen = np.zeros(len(T), bool)
    for i in np.argsort(-score):
        if chosen.sum() >= target or score[i] < 0.2:
            break
        run = 1                                       # eighths in a row (16ths ignored here)
        j = i - 2
        while j >= 0 and chosen[j]:
            run += 1
            j -= 2
        j = i + 2
        while j < len(T) and chosen[j]:
            run += 1
            j += 2
        if run > maxrun:
            continue
        chosen[i] = True

    # 2) sixteenth bursts: a drum hit between two eighths, right next to exactly one note
    if n16:
        used = []
        for i in np.argsort(-a):
            if len(used) >= n16 or a[i] < 0.2:
                break
            if eighth[i] or chosen[i] or i == 0 or i + 1 >= len(T):
                continue
            if chosen[i - 1] == chosen[i + 1]:
                continue
            if sum(1 for j in used if j // 16 == i // 16) >= 2 or any(abs(i - j) <= 4 for j in used):
                continue
            chosen[i] = True
            used.append(i)

    # 3) DON / KA from the kind of drum: kick -> DON, snare / cymbal -> KA
    kick_share = KI / (np.percentile(KI[KI > 0], 75) + 1e-9) - \
        np.maximum(SN / (np.percentile(SN[SN > 0], 75) + 1e-9), 0.6 * CY / (np.percentile(CY[CY > 0], 75) + 1e-9))
    kick_share += np.where(np.isin(pos, [0, 8]), 0.3, 0) - np.where(np.isin(pos, [4, 12]), 0.3, 0)
    idx = np.where(chosen)[0]
    order = idx[np.argsort(-kick_share[idx])]
    n_don = int(np.clip((kick_share[idx] > 0).mean(), 0.45, 0.65) * len(idx))
    grid = ["."] * len(T)
    for r, i in enumerate(order):
        grid[i] = "d" if r < n_don else "k"

    # 4) big notes on the accents: the strongest hits on a beat, with a cymbal crash,
    #    on beat 1 or 3 of a bar (mostly 1), about one every 4 bars and at least 2 bars apart; the neighbours within an
    #    eighth are cleared so both sticks are free
    accent = np.where(np.isin(pos, [0, 8]) & chosen,                  # beats 1 and 3 of a bar
                      a * (1 + CY / (np.percentile(CY[CY > 0], 90) + 1e-9)) * np.where(pos == 0, 1.3, 1.0), 0)
    n_big = max(4, nbars // 4)
    bigs = []
    for i in np.argsort(-accent):
        if len(bigs) >= n_big or accent[i] <= 0:
            break
        if any(abs(i - j) < 32 for j in bigs):
            continue
        bigs.append(i)
    last = (nbars - 1) * 16                            # end on a big DON
    grid[last] = "d"
    chosen[last] = True
    bigs = [b for b in bigs if abs(b - last) >= 32] + [last]
    for i in bigs:
        grid[i] = grid[i].upper()
        for j in (i - 2, i - 1, i + 1, i + 2):
            if 0 <= j < len(T):
                grid[j] = "."

    slots = 16 if n16 else 8
    step = 16 // slots
    bars = ["".join(grid[b * 16 + j] for j in range(0, 16, step)) for b in range(nbars)]
    lead = bar0 - start
    text = (f"# title: {title}\n# bpm: {bpm:g}\n# lead_in: {lead:.3f}\n# audio: {audio_rel}\n"
            f"// made by auto_chart.py from the drum hits: {slots} positions per bar.  "
            f"d = DON  k = KA  D/K = big (both sticks)  . = rest\n" + "\n".join(bars) + "\n")
    n = sum(c != "." for c in grid)
    print(f"   notes {n}: DON {sum(c in 'dD' for c in grid)}, KA {sum(c in 'kK' for c in grid)}, "
          f"big {sum(c in 'DK' for c in grid)}, sixteenths {sum(1 for i in range(len(T)) if grid[i] != '.' and not eighth[i])}")
    return text, bpm, n, lead


def make_vocal_chart(x, xl, xr, start, end, title, audio_rel, density, n16):
    """Notes on the singer's syllables; DON on loud / low syllables, KA on soft / high
    ones; big notes on the strongest syllables that fall on a beat. Bars without
    singing (intro, solo) get a light drum pattern so the players are not idle."""
    f = features(x)
    bpm, ph = find_tempo(f["all"], start, end)
    beat = 60 / bpm
    dpk = drum_peaks(f["all"])
    vflux, loud, cen, active = vocal_features(xl, xr)
    vpk = drum_peaks(vflux)                            # same peak picking, on the voice

    k0 = math.ceil((start - ph) / beat)
    beats = [ph + k * beat for k in range(k0, int((end - ph) / beat))]

    def dhit(t, sig, w=3):
        i = int(round(t * FPS))
        lo, hi = max(0, i - w), min(len(sig), i + w + 1)
        return float(sig[lo:hi].max()) if dpk[lo:hi].any() else 0.0

    back = [np.mean([dhit(b, f["snare"]) for b in beats[(m + 1) % 4::4] + beats[(m + 3) % 4::4]]) for m in range(4)]
    k = k0 + int(np.argmax(back))
    while ph + k * beat < start + 2.0:
        k += 4
    bar0 = ph + k * beat
    nbars = int((end - 2.5 - bar0) // (4 * beat))
    s16 = beat / 4
    n = nbars * 16
    pos = np.arange(n) % 16

    # every vocal onset goes to its nearest sixteenth (one slot per onset)
    v = np.zeros(n)
    vf = np.zeros(n, int)                              # frame of that onset
    for fi in np.where(vpk)[0]:
        t = fi / FPS
        i = int(round((t - bar0) / s16))
        if 0 <= i < n and abs(t - (bar0 + i * s16)) < 0.045 and vflux[fi] > v[i]:
            v[i], vf[i] = vflux[fi], fi
    vn = v / (np.percentile(v[v > 0], 75) + 1e-9) if (v > 0).any() else v

    score = vn * np.where(pos % 2 == 0, 1.15, 1.0) * np.where(pos % 4 == 0, 1.1, 1.0)
    target = int(density * nbars * 4 * beat)
    chosen = np.zeros(n, bool)
    for i in np.argsort(-score):
        if chosen.sum() >= target or score[i] < 0.15:
            break
        # never three notes a sixteenth apart in a row
        if pos[i] % 2 == 1 or (i > 0 and chosen[i - 1]) or (i + 1 < n and chosen[i + 1]):
            run = [j for j in (i - 2, i - 1, i + 1, i + 2) if 0 <= j < n and chosen[j]]
            if (i - 1 in run and i - 2 in run) or (i + 1 in run and i + 2 in run) or (i - 1 in run and i + 1 in run):
                continue
        chosen[i] = True
    n_six = sum(1 for i in range(n) if chosen[i] and pos[i] % 2 == 1)
    if n16 is not None and n_six > n16:                # keep only the strongest sixteenths
        six = sorted([i for i in range(n) if chosen[i] and pos[i] % 2 == 1], key=lambda i: score[i])
        for i in six[: n_six - n16]:
            chosen[i] = False

    is_vocal = chosen.copy()
    # bars without singing: light drum pattern (kick -> DON, snare -> KA) on the beats
    kn = f["kick"] / (np.percentile(f["kick"][dpk], 75) + 1e-9)
    sn = f["snare"] / (np.percentile(f["snare"][dpk], 75) + 1e-9)
    for b in range(nbars):
        sl = slice(b * 16, (b + 1) * 16)
        if chosen[sl].sum() >= 2:
            continue
        for p in (0, 4, 8, 12):
            i = b * 16 + p
            t = bar0 + i * s16
            if max(dhit(t, kn), dhit(t, sn)) > 0.4:
                chosen[i] = True

    # not enough sung syllables for the wanted density (slow or sparse singing):
    # fill up with the strongest kick / snare hits on eighths, away from other notes
    if chosen.sum() < target:
        cand = []
        for i in range(0, n, 2):
            if chosen[i] or (i > 0 and chosen[i - 1]) or (i + 1 < n and chosen[i + 1]):
                continue
            t = bar0 + i * s16
            cand.append((max(dhit(t, kn), dhit(t, sn)) * (1.2 if pos[i] % 4 == 0 else 1.0), i))
        for sc_, i in sorted(cand, reverse=True):
            if chosen.sum() >= target or sc_ < 0.3:
                break
            run, j = 1, i - 2
            while j >= 0 and chosen[j]:
                run, j = run + 1, j - 2
            j = i + 2
            while j < n and chosen[j]:
                run, j = run + 1, j + 2
            if run <= 4:
                chosen[i] = True

    grid = ["."] * n
    vi = [i for i in range(n) if is_vocal[i]]
    if vi:
        lz = np.array([loud[vf[i]] for i in vi])
        cz = np.array([cen[vf[i]] for i in vi])
        sc = (lz - lz.mean()) / (lz.std() + 1e-9) - (cz - cz.mean()) / (cz.std() + 1e-9) \
            + np.array([0.4 if pos[i] % 4 == 0 else 0.0 for i in vi])
        order = [vi[j] for j in np.argsort(-sc)]
        for r, i in enumerate(order):
            grid[i] = "d" if r < int(0.55 * len(order)) else "k"
    for i in range(n):
        if chosen[i] and not is_vocal[i]:
            t = bar0 + i * s16
            grid[i] = "d" if dhit(t, kn) >= dhit(t, sn) else "k"

    # big notes: the strongest sung syllables on a beat, ~1 every 4 bars, >= 2 bars apart
    acc = np.array([vn[i] * (1 + 0.5 * (loud[vf[i]] > np.percentile(loud, 90))) * (1.2 if pos[i] in (0, 8) else 1.0)
                    if is_vocal[i] and pos[i] % 4 == 0 else 0.0 for i in range(n)])
    bigs = []
    for i in np.argsort(-acc):
        if len(bigs) >= max(4, nbars // 4) or acc[i] <= 0:
            break
        if all(abs(i - j) >= 32 for j in bigs):
            bigs.append(i)
    last = (nbars - 1) * 16
    grid[last] = "d"
    bigs = [b for b in bigs if abs(b - last) >= 32] + [last]
    for i in bigs:
        grid[i] = grid[i].upper()
        for j in (i - 2, i - 1, i + 1, i + 2):
            if 0 <= j < n:
                grid[j] = "."

    bars = ["".join(grid[b * 16:(b + 1) * 16]) for b in range(nbars)]
    lead = bar0 - start
    text = (f"# title: {title}\n# bpm: {bpm:g}\n# lead_in: {lead:.3f}\n# audio: {audio_rel}\n"
            f"// made by auto_chart.py from the VOCALS (singing; drums only where nobody sings): "
            f"16 positions per bar.  d = DON  k = KA  D/K = big (both sticks)  . = rest\n" + "\n".join(bars) + "\n")
    cnt = sum(c != "." for c in grid)
    print(f"   notes {cnt}: from the voice {sum(1 for i in range(n) if grid[i] != '.' and is_vocal[i])}, "
          f"DON {sum(c in 'dD' for c in grid)}, KA {sum(c in 'kK' for c in grid)}, big {sum(c in 'DK' for c in grid)}, "
          f"sixteenths {sum(1 for i in range(n) if grid[i] != '.' and pos[i] % 2 == 1)}, "
          f"bars without singing {sum(1 for b in range(nbars) if not is_vocal[b * 16:(b + 1) * 16].any())}")
    return text, bpm, cnt, lead


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio")
    ap.add_argument("--title")
    ap.add_argument("--start", help="m:ss or seconds (default: start of the song)")
    ap.add_argument("--end", help="m:ss or seconds (default: end of the song)")
    ap.add_argument("--level", choices=LEVELS, default="hard")
    ap.add_argument("--density", type=float, help="notes per second (overrides --level)")
    ap.add_argument("--sixteenths", type=int, help="number of sixteenth-note bursts (overrides --level)")
    ap.add_argument("--name", help="file name for the chart / cut music (default: from the music file)")
    ap.add_argument("--follow", choices=["drums", "vocals"], default="drums",
                    help="put the notes on the drum hits (default) or on the singing")
    args = ap.parse_args()

    src = os.path.abspath(args.audio)
    name = args.name or re.sub(r"[^\w\-]+", "_", os.path.splitext(os.path.basename(src))[0])
    x = decode(src)
    length = len(x) / SR
    start = seconds(args.start) or 0.0
    end = min(seconds(args.end) or length, length)
    density, maxrun, n16 = LEVELS[args.level]
    if args.density:
        density = args.density
    if args.sixteenths is not None:
        n16 = args.sixteenths

    # the cut music: song time 0 = start
    music_dir = os.path.join(HERE, "music")
    cut = os.path.join(music_dir, f"{name}_cut.ogg")
    fade = [f"afade=t=out:st={max(0.0, end - start - 2.0):.2f}:d=2"]
    if start > 0:
        fade.insert(0, "afade=t=in:st=0:d=0.4")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", src,
                    "-af", ",".join(fade), "-ac", "2", "-ar", "44100", "-c:a", "libvorbis", "-q:a", "5", cut],
                   check=True)

    xc = decode(cut)                                   # analyse exactly what the game will play
    rel = os.path.relpath(cut, os.path.join(HERE, "charts"))
    if args.follow == "vocals":
        xl, xr = decode_stereo(cut)
        text, bpm, n, lead = make_vocal_chart(xc, xl, xr, 0.0, len(xc) / SR, args.title or name, rel, density,
                                              args.sixteenths)
    else:
        text, bpm, n, lead = make_chart(xc, 0.0, len(xc) / SR, args.title or name, rel, density, maxrun, n16)
    out = os.path.join(HERE, "charts", f"{name}.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"{out}: {bpm:g} BPM, {n} notes ({n / (len(xc) / SR):.2f} per second), first bar at {lead:.2f} s")
    print(f"music: {cut} ({len(xc) / SR:.1f} s)")


if __name__ == "__main__":
    sys.exit(main())
