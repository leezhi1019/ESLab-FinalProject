#!/usr/bin/env python3
"""
AirTaiko - make a chart for a song by tapping along on the keyboard.

    python record_chart.py music/mysong.mp3 --title "My Song"
    python record_chart.py music/mysong.mp3 --title "My Song" --bpm 128     # skip step 1
    python record_chart.py music/mysong.mp3 --title "My Song" --slots 16    # 16th notes

Step 1  (only without --bpm)  the music plays: tap SPACE on every beat, at least
        16 times, then press ENTER. The tempo (BPM) and where the beats are
        come from your taps.
Step 2  the music plays again: tap the notes you want.
            F / J   DON        D / K   KA
            G / H   big DON    S / L   big KA
        ENTER (or the end of the song) finishes. Every tap is moved to the
        nearest grid position (--slots 8 = eighth notes, 16 = sixteenths).
The chart is written to charts/<name>.txt and shows up in the game's song list.
Open the file to fix single notes by hand (one line = one bar).
"""
import argparse
import math
import os
import re
import sys
import time

import pygame

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import taiko_game as tg          # noqa: E402  (fonts and colours)

KEYS = {pygame.K_f: "d", pygame.K_j: "d", pygame.K_d: "k", pygame.K_k: "k",
        pygame.K_g: "D", pygame.K_h: "D", pygame.K_s: "K", pygame.K_l: "K"}


def fit_beats(taps):
    """Taps on every beat -> (beat length [s], time of one beat [s])."""
    iv = sorted(b - a for a, b in zip(taps, taps[1:]))
    est = iv[len(iv) // 2]                                 # median interval
    k = [round((t - taps[0]) / est) for t in taps]
    n = len(taps)
    mk, mt = sum(k) / n, sum(taps) / n
    beat = sum((ki - mk) * (ti - mt) for ki, ti in zip(k, taps)) / sum((ki - mk) ** 2 for ki in k)
    bpm = 60 / beat
    if abs(bpm - round(bpm)) < 0.35:                       # 127.8 -> 128
        bpm = round(bpm)
        beat = 60 / bpm
    phase = sum(ti - ki * beat for ki, ti in zip(k, taps)) / n
    return beat, phase % beat


def build_chart(notes, beat, phase, slots, title, audio_rel):
    """notes: [(time, char)] -> chart text."""
    bar = 4 * beat
    step = bar / slots
    grid = {}
    for t, c in sorted(notes):
        i = round((t - phase) / step)
        grid.setdefault(i, c)                              # two taps in one slot: keep the first
    first = min(grid)
    bar0 = math.floor(first / slots)                       # bar that holds the first note
    lead_in = phase + bar0 * bar
    last_bar = max(grid) // slots
    lines = [f"# title: {title}", f"# bpm: {60 / beat:g}", f"# lead_in: {lead_in:.3f}",
             f"# audio: {audio_rel}",
             "// recorded with record_chart.py   d = DON  k = KA  D/K = big  . = rest   one line = one bar"]
    for b in range(bar0, last_bar + 1):
        lines.append("".join(grid.get(b * slots + j, ".") for j in range(slots)))
    return "\n".join(lines) + "\n", lead_in


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", help="music file (mp3 / ogg / wav)")
    ap.add_argument("--title", help="song name shown in the game")
    ap.add_argument("--bpm", type=float, help="tempo, if you know it (skips step 1)")
    ap.add_argument("--slots", type=int, default=8, help="positions per bar: 8 = eighth notes, 16 = sixteenths")
    ap.add_argument("--out", help="chart file (default charts/<music name>.txt)")
    args = ap.parse_args()

    audio = os.path.abspath(args.audio)
    name = os.path.splitext(os.path.basename(audio))[0]
    title = args.title or name
    out = args.out or os.path.join(HERE, "charts", re.sub(r"[^\w\-]+", "_", name) + ".txt")
    audio_rel = os.path.relpath(audio, os.path.dirname(os.path.abspath(out)))

    pygame.mixer.pre_init(44100, -16, 2, 256)
    pygame.init()
    screen = pygame.display.set_mode((tg.W, tg.H), pygame.SCALED | pygame.RESIZABLE)
    pygame.display.set_caption("AirTaiko - record a chart")
    fonts = tg.make_fonts()
    sounds = tg.make_sounds()
    clock = pygame.time.Clock()

    def text(font, s, col, **pos):
        img = fonts[font].render(s, True, col)
        screen.blit(img, img.get_rect(**pos))

    def play_once(title_line, help_line, on_key, extra=None):
        """Play the music once; on_key(key, song_time) for every key. ENTER stops."""
        pygame.mixer.music.load(audio)
        pygame.mixer.music.play()
        start = time.perf_counter()
        flash = 0
        while True:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit(0)
                if ev.type == pygame.KEYDOWN:
                    if ev.key == pygame.K_ESCAPE:
                        pygame.quit()
                        sys.exit(0)
                    if ev.key == pygame.K_RETURN:
                        pygame.mixer.music.stop()
                        return
                    if on_key(ev.key, time.perf_counter() - start):
                        flash = time.perf_counter()
            if not pygame.mixer.music.get_busy():
                return
            t = time.perf_counter() - start
            screen.fill(tg.BG_TOP)
            text("l", title_line, tg.INK, midtop=(tg.W // 2, 90))
            text("s", help_line, tg.GREY, midtop=(tg.W // 2, 170))
            text("num_l", f"{int(t // 60)}:{t % 60:04.1f}", tg.AMBER, midtop=(tg.W // 2, 240))
            if extra:
                text("s", extra(), tg.INK, midtop=(tg.W // 2, 330))
            if time.perf_counter() - flash < 0.08:
                tg.aa_circle(screen, tg.GOLD, (tg.W // 2, 450), 30)
            text("xs", "ENTER 結束這一步    ESC 離開", tg.DIM, midbottom=(tg.W // 2, tg.H - 20))
            pygame.display.flip()
            clock.tick(240)

    # ---- step 1: tempo
    if args.bpm:
        beat, phase = 60 / args.bpm, None
    else:
        taps = []

        def on_beat(key, t):
            if key == pygame.K_SPACE:
                taps.append(t)
                sounds["tick"].play()
                return True
            return False

        while True:
            taps.clear()
            play_once("步驟 1：跟著拍子按空白鍵", "每一拍按一下，至少 16 下，然後按 ENTER", on_beat,
                      lambda: f"已按 {len(taps)} 下" + (f"　約 {60 / fit_beats(taps)[0]:.1f} BPM" if len(taps) >= 4 else ""))
            if len(taps) >= 8:
                break
            print("not enough taps, again")
        beat, phase = fit_beats(taps)
        print(f"tempo {60 / beat:g} BPM, a beat at {phase:.3f} s")

    # ---- step 2: notes
    notes = []

    def on_note(key, t):
        c = KEYS.get(key)
        if c is None:
            return False
        notes.append((t, c))
        sounds[tg.DON if c in "dD" else tg.KA].play()
        return True

    play_once(f"步驟 2：打出音符（{60 / beat:g} BPM）", "F/J 咚　D/K 咔　G/H 大咚　S/L 大咔", on_note,
              lambda: f"已記錄 {len(notes)} 個音符")
    pygame.quit()
    if not notes:
        print("no notes recorded")
        return
    if phase is None:                                       # --bpm given: align the grid to the first note
        phase = notes[0][0] % beat
    chart, lead_in = build_chart(notes, beat, phase, args.slots, title, audio_rel)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(chart)
    print(f"wrote {out}: {len(notes)} notes, first bar at {lead_in:.2f} s")
    if lead_in < 1.5:
        print("!!! the first note comes very early in the song; players get little time to see it")


if __name__ == "__main__":
    main()
