#!/usr/bin/env python3
"""
AirTaiko - game screen.

    python taiko_game.py                       # connect to TAIKO-L / TAIKO-R over BLE, keyboard also works
    python taiko_game.py --no-ble              # keyboard only (no boards needed)
    python taiko_game.py --chart charts/practice.txt
    python taiko_game.py --offset 30           # hits arrive 30 ms late on this setup -> compensate

Keys:
    UP / DOWN  choose a song (title screen)    SPACE  start / play again
    BACKSPACE  back to the song list            ESC    quit
    F / J      DON (left / right)              D / K  KA (left / right)
    [ / ]      timing offset -5 / +5 ms        C      metronome click on / off
    TAB        full screen on / off (the window can also be resized)
    S          swap left / right stick (remembered in sticks.json)

Run it from the tools venv (needs pygame, numpy, bleak):
    cd ../tools && source venv/bin/activate && cd ../game && python taiko_game.py
"""
import argparse
import asyncio
import glob
import json
import math
import os
import queue
import sys
import threading
import time

import numpy as np
import pygame
import pygame.gfxdraw

from chart import DON, KA, load
from judge import Judge
from player_model import N_LEARN, PlayerModel, features

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

# ---------------------------------------------------------------- layout
W, H = 1280, 560
LEFT_W = 250              # drum panel on the left
LANE_Y = 270              # centre of the note lane
LANE_H = 160
JUDGE_X = 360             # judgment circle
PX_PER_BEAT = 250         # distance between notes one beat apart [px]: the same in every song;
                          # the scroll speed follows the BPM (120 BPM -> 500 px/s, 140 -> 583, 108 -> 450)
GRACE = 0.06              # wait this long before calling a note MISS (late BLE packets)
DRUM_C = (LEFT_W // 2, LANE_Y)
CLEAR_LINE = 0.6          # gauge: "clear" if accuracy reaches 60 %
CALIB_SEND = 1.5          # hold-still screen: ask the boards to learn "up" after 1.5 s ...
CALIB_TIME = 3.0          # ... (they average 0.3 s); after 3 s: 5 DON + 5 KA per stick
READY_TIME = 1.2          # "calibration done" screen before the song

# ---------------------------------------------------------------- colours
# light, warm theme (2026-12-10)
BG_TOP = (255, 246, 230)
BG_BOT = (252, 222, 188)
LANE = (110, 70, 50)          # warm brown lane: red / blue notes stand out on it
LANE_DARK = (92, 58, 42)
LANE_EDGE = (232, 160, 70)
PANEL = (255, 251, 244)       # cards
PANEL_EDGE = (238, 210, 178)
INK = (78, 48, 34)            # main text
WHITE = (255, 252, 246)       # note rims, text on the lane
CREAM = (255, 238, 205)
GREY = (150, 112, 88)         # secondary text
DIM = (196, 166, 142)
RED = (238, 78, 54)
BLUE = (60, 160, 214)
GOLD = (255, 196, 60)         # fills, bursts
AMBER = (214, 128, 16)        # gold text on the light background
GREEN = (84, 176, 92)
KIND_COLOR = {DON: RED, KA: BLUE}
KIND_NAME = {DON: "咚", KA: "咔"}

RESULT_TEXT = {"GOOD": ("良", AMBER), "OK": ("可", INK), "BAD": ("不可", GREY),
               "MISS": ("MISS", DIM), "BIG": ("大!", AMBER),
               "early": ("太早", DIM), "wrong": ("打錯鼓", DIM), "half": ("要雙手！", GREY)}


# ---------------------------------------------------------------- fonts
def find_font(paths, names):
    for p in paths:
        if os.path.exists(p):
            return p
    for n in names:
        p = pygame.font.match_font(n)
        if p:
            return p
    return None


def make_fonts():
    cjk = find_font(
        ["/System/Library/Fonts/STHeiti Medium.ttc",           # macOS: Heiti TC
         "/System/Library/Fonts/PingFang.ttc",
         "/System/Library/Fonts/Hiragino Sans GB.ttc",
         "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
         "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
         "C:/Windows/Fonts/msjhbd.ttc"],
        ["pingfangtc", "heititc", "notosanscjktc", "microsoftjhenghei", "arialunicodems"])
    num = find_font(
        ["/System/Library/Fonts/Avenir Next Condensed.ttc",
         "/System/Library/Fonts/Avenir Next.ttc",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
        ["avenirnextcondensed", "helveticaneue", "arial"])

    def f(path, size, bold=False):
        font = pygame.font.Font(path, size) if path else pygame.font.SysFont("arial", size)
        font.set_bold(bold and path is None)
        return font

    return {
        "num_xl": f(num, 96, True), "num_l": f(num, 54, True), "num_m": f(num, 34, True), "num_s": f(num, 22, True),
        "xl": f(cjk, 72), "l": f(cjk, 48), "m": f(cjk, 28), "s": f(cjk, 20), "xs": f(cjk, 16),
        "has_cjk": cjk is not None,
    }


# ---------------------------------------------------------------- small drawing helpers
def aa_circle(surf, color, c, r, width=0):
    x, y, r = int(c[0]), int(c[1]), int(r)
    if width == 0:
        pygame.gfxdraw.filled_circle(surf, x, y, r, color)
        pygame.gfxdraw.aacircle(surf, x, y, r, color)
    else:
        for i in range(width):
            pygame.gfxdraw.aacircle(surf, x, y, r - i, color)


def ring_half(surf, color, c, r_out, r_in, side):
    """Half of an annulus (side -1 = left half, +1 = right half). r_in 0 = half disc."""
    steps = 40
    a0 = -math.pi / 2 if side > 0 else math.pi / 2
    angles = [a0 + math.pi * i / steps for i in range(steps + 1)]
    pts = [(c[0] + r_out * math.cos(a), c[1] + r_out * math.sin(a)) for a in angles]
    pts += [(c[0] + r_in * math.cos(a), c[1] + r_in * math.sin(a)) for a in reversed(angles)]
    pygame.gfxdraw.aapolygon(surf, pts, color)
    pygame.gfxdraw.filled_polygon(surf, pts, color)


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def glow_sprite(color, r):
    """Soft round glow, made once."""
    s = pygame.Surface((2 * r, 2 * r), pygame.SRCALPHA)
    for i in range(r, 0, -2):
        a = int(110 * (1 - i / r) ** 2)
        pygame.draw.circle(s, (*color, a), (r, r), i)
    return s


def text(surf, font, s, color, **pos):
    img = font.render(s, True, color)
    surf.blit(img, img.get_rect(**pos))
    return img.get_rect(**pos)


def rounded(surf, color, rect, radius=14, alpha=None):
    if alpha is None:
        pygame.draw.rect(surf, color, rect, border_radius=radius)
    else:
        s = pygame.Surface((rect[2], rect[3]), pygame.SRCALPHA)
        pygame.draw.rect(s, (*color, alpha), (0, 0, rect[2], rect[3]), border_radius=radius)
        surf.blit(s, rect[:2])


def draw_note(surf, x, y, kind, big=False, dim=False, scale=1.0):
    r = (50 if big else 34) * scale
    col = KIND_COLOR[kind]
    if dim:
        col = mix(col, LANE, 0.6)
    aa_circle(surf, (62, 36, 24), (x, y), r + 4)
    aa_circle(surf, (250, 246, 236) if not dim else (120, 118, 120), (x, y), r + 1)
    aa_circle(surf, col, (x, y), r - 3)
    hl = mix(col, (255, 255, 255), 0.35)
    aa_circle(surf, hl, (x - r * 0.28, y - r * 0.30), r * 0.30)
    aa_circle(surf, col, (x - r * 0.20, y - r * 0.20), r * 0.30)


# ---------------------------------------------------------------- sounds
def drum_waves(sr=44100):
    """The synthesized hit sounds as float arrays.
    2026-12-15: DON was a 70 Hz sine - laptop speakers hardly play that, so it was
    dull and quiet. Now ~120 Hz with harmonics and a soft attack, a bit saturated.
    KA was 1800 Hz + white noise (too sharp); now a lower, woody knock."""
    rng = np.random.default_rng(0)

    def smooth(x, n):                                       # simple low-pass (moving average)
        return np.convolve(x, np.ones(n) / n, mode="same")

    # DON: a big drum skin - pitch falls from ~200 Hz to ~115 Hz, plus overtones
    t = np.arange(int(sr * 0.40)) / sr
    f = 115 + 85 * np.exp(-t * 28)
    ph = 2 * np.pi * np.cumsum(f) / sr
    body = (np.sin(ph) + 0.45 * np.sin(2 * ph) + 0.20 * np.sin(3.01 * ph)) * np.exp(-t * 9)
    attack = smooth(rng.uniform(-1, 1, len(t)), 6) * np.exp(-t * 120) * 0.9
    don = np.tanh(1.8 * (body + attack))
    don /= np.max(np.abs(don))

    # KA: the wooden rim - two low "wood" partials and a soft click, short
    t = np.arange(int(sr * 0.10)) / sr
    wood = (np.sin(2 * np.pi * 820 * t) + 0.6 * np.sin(2 * np.pi * 1240 * t)) * np.exp(-t * 45)
    click = smooth(rng.uniform(-1, 1, len(t)), 8) * np.exp(-t * 160) * 0.8
    ka = wood + click
    ka /= np.max(np.abs(ka))

    t = np.arange(int(sr * 0.03)) / sr                         # metronome tick
    tick = np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 150)
    return {DON: don, KA: ka, "tick": tick}


def make_sounds():
    """Synthesized drum sounds, so no audio files are needed."""
    w = drum_waves()

    def to_sound(x, vol):
        a = (np.clip(x * vol, -1, 1) * 32767).astype(np.int16)
        return pygame.sndarray.make_sound(np.ascontiguousarray(np.column_stack([a, a])))

    return {DON: to_sound(w[DON], 1.0), KA: to_sound(w[KA], 0.55), "tick": to_sound(w["tick"], 0.35)}


# ---------------------------------------------------------------- music
def load_music(chart):
    """Load the chart's music (ogg / mp3 / wav). Returns True if there is music to play."""
    if not chart.audio:
        return False
    if not os.path.exists(chart.audio):
        print(f"!!! music file not found: {chart.audio}")
        return False
    try:
        pygame.mixer.music.load(chart.audio)
        pygame.mixer.music.set_volume(chart.volume)
        return True
    except pygame.error as e:
        print(f"!!! cannot play {chart.audio}: {e}")
        return False


def stop_music():
    try:
        pygame.mixer.music.stop()
    except pygame.error:
        pass


# ---------------------------------------------------------------- BLE input
class BleInput(threading.Thread):
    """Connects to the drumsticks in a background thread and puts hits into a queue.
    Each item: (stick, kind, hit_time_on_perf_counter, jitter, axis_cos, extra)."""

    def __init__(self, q):
        super().__init__(daemon=True)
        self.q = q
        self.status = "BLE: 搜尋鼓棒中 ..."
        self.stop_evt = threading.Event()
        self.links = []

    def stick_state(self):
        """{'L': True/False/None, 'R': ...}  True = connected, False = lost, None = not found."""
        st = {"L": None, "R": None}
        for l in self.links:
            st[l.name[-1]] = l.connected
        return st

    def run(self):
        try:
            asyncio.run(self._main())
        except Exception as e:  # noqa: BLE001
            self.status = f"BLE error: {e}"

    # Left / right is decided HERE, not by the board's name: holding USER during
    # RESET was unreliable, and two boards called TAIKO-L used to leave one unused.
    # The choice is remembered per board address in sticks.json; key S swaps.
    SIDES_FILE = os.path.join(HERE, "sticks.json")

    def _load_sides(self):
        try:
            with open(self.SIDES_FILE) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_sides(self):
        sides = self._load_sides()
        for l in self.links:
            sides[l.device.address] = l.name[-1]
        try:
            with open(self.SIDES_FILE, "w") as f:
                json.dump(sides, f, indent=1)
        except OSError:
            pass

    def swap(self):
        """Key S: exchange left and right."""
        for l in self.links:
            l.name = "TAIKO-" + ("R" if l.name[-1] == "L" else "L")
        self._save_sides()
        self._update_status()
        print("swapped:", ", ".join(f"{l.device.address[:8]} = {l.name}" for l in self.links))

    def _update_status(self):
        if self.links:
            self.status = "BLE: " + ", ".join(sorted(l.name for l in self.links)) + " 已連線"
        else:
            self.status = "BLE: 連線失敗，只能用鍵盤"

    def calibrate(self):
        """Called from the game thread: every connected stick re-learns "up" now."""
        loop = getattr(self, "loop", None)
        if loop is None:
            return
        for l in self.links:
            if l.connected:
                asyncio.run_coroutine_threadsafe(l.calibrate(), loop)

    async def _main(self):
        from ble_monitor import TaikoLink, find_all_sticks
        self.loop = asyncio.get_running_loop()

        found = (await find_all_sticks(timeout=6.0))[:2]
        if not found:
            self.status = "BLE: 找不到鼓棒，只能用鍵盤"
            return

        remembered = self._load_sides()
        taken = set()
        plan = []
        for name, dev, _ in found:                    # remembered side first
            side = remembered.get(dev.address)
            if side in ("L", "R") and side not in taken:
                taken.add(side)
                plan.append([dev, side])
            else:
                plan.append([dev, None])
        for p in plan:                                # then the advertised name, else the free side
            if p[1] is None:
                name_side = next(n for n, d, _ in found if d is p[0])[-1]
                p[1] = name_side if name_side in ("L", "R") and name_side not in taken else \
                    ("L" if "L" not in taken else "R")
                taken.add(p[1])

        for dev, side in plan:
            link = TaikoLink(dev, None, name="TAIKO-" + side)

            def on_hit(stick, kind, peak, hit_pc, jitter, seq, axis=None, extra=None, link=link):
                stick = 0 if link.name[-1] == "L" else 1   # our choice, not the board's
                self.q.put((stick, kind, hit_pc, jitter, axis, dict(extra or {}, peak=peak)))

            link.on_hit = on_hit
            try:
                await link.connect()
                self.links.append(link)
                print(f">>> {dev.address} connected as {link.name}")
            except Exception as e:  # noqa: BLE001
                print(f"could not connect {dev.address}: {e}")
        self._save_sides()
        self._update_status()
        while not self.stop_evt.is_set():
            if self.links and not any(l.connected for l in self.links):
                self.status = "BLE: 斷線了"
            await asyncio.sleep(0.2)
        for link in self.links:
            await link.disconnect()


# ---------------------------------------------------------------- game
class Game:
    def __init__(self, args):
        self.args = args
        self.charts = sorted(glob.glob(os.path.join(HERE, "charts", "*.txt")))
        self.chart_path = os.path.abspath(args.chart)
        if self.chart_path not in self.charts:
            self.charts.append(self.chart_path)
        self.offset = args.offset / 1000.0    # subtracted from every hit time
        self.click = not args.no_click
        self.state = "title"
        self.ble = None
        self.model = PlayerModel()            # per-player DON / KA, learned before every song
        self.learn_kind = DON
        self.learn_log = []                   # calibration hits, written into the song's log
        self.log = None
        self.flash = {}                       # (stick, kind) -> last hit time (drum + circle)
        self.feedback = ("", 0.0)             # (text, time shown)
        self.last_error = None
        self.effects = []                     # bursts and flying notes
        self.err_hist = []                    # (error_s, time) of recent hits, for the meter
        self.new_song()

    def new_song(self):
        self.close_log()
        stop_music()
        self.music_started = False
        self.has_music = False
        self.chart = load(self.chart_path)
        self.judge = Judge(self.chart)
        self.start = None
        self.next_tick = None
        self.feedback = ("", 0.0)
        self.last_error = None
        self.effects = []
        self.err_hist = []
        bar = 4 * self.chart.beat
        n = int((self.chart.length - self.chart.lead_in) / bar) + 1
        self.bar_times = [self.chart.lead_in + i * bar for i in range(n)]

    def select(self, step):
        i = self.charts.index(self.chart_path)
        self.chart_path = self.charts[(i + step) % len(self.charts)]
        self.new_song()

    def song_time(self, pc=None):
        return (time.perf_counter() if pc is None else pc) - self.start

    def close_log(self):
        if getattr(self, "log", None):
            self.log.close()
            self.log = None

    def prepare(self, ble):
        """SPACE: calibration before every song (2026-12-15), then the song.
          1. hold still 3 s: the boards re-learn which way is up,
          2. every stick hits DON 5 times, 3. and KA 5 times: the game learns how
             THIS player hits (player_model.py) and decides DON / KA itself.
        Keyboard only: start at once."""
        if ble is None or not any(l.connected for l in ble.links):
            self.begin()
            return
        self.new_song()
        self.model.reset()
        self.learn_log = []
        self.state = "calib"
        self.calib_t0 = time.perf_counter()
        self.calib_sent = False

    def learn_sticks(self):
        st = self.ble.stick_state() if self.ble else {}
        return [0 if k == "L" else 1 for k, v in sorted(st.items()) if v]

    def learn_hit(self, stick, axis, extra):
        """A hit during the DON / KA calibration screens."""
        feats = features(axis, extra)
        if self.model.add(stick, self.learn_kind, feats):
            self.learn_log.append((stick, self.learn_kind, feats))
        sticks = self.learn_sticks()
        if sticks and self.model.done(sticks, self.learn_kind):
            if self.learn_kind == DON:
                self.learn_kind = KA
            else:
                self.state = "ready"
                self.calib_t0 = time.perf_counter()
                for s in sticks:
                    print(f"[model] {'LR'[s]}: {self.model.describe(s)}")

    def classify(self, stick, board_kind, axis, extra):
        return self.model.classify(stick, features(axis, extra), board_kind)

    def begin(self):
        self.new_song()
        os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
        name = time.strftime("%Y%m%d_%H%M%S") + "_" + os.path.splitext(os.path.basename(self.chart_path))[0]
        self.log = open(os.path.join(HERE, "logs", name + ".csv"), "w")
        self.log.write("song_t,kind,stick,source,result,note_t,note_kind,error_ms,offset_ms,jitter_ms,"
                       "axis_cos,swing_cos,spike_cos,peak_mg,board_kind\n")
        for stick, kind, f in self.learn_log:               # the calibration hits of this song
            k = "DON" if kind == DON else "KA"
            self.log.write(f",{k},{stick},calib,CALIB,,{k},,,,{f[0]},{f[2]},{f[1]},,\n")
        self.state = "play"
        self.has_music = load_music(self.chart)
        if self.has_music:
            self.click = False                 # the music has its own beat (C turns the click back on)
        self.start = time.perf_counter() + 0.3
        beat = self.chart.beat
        lead = self.chart.lead_in
        self.next_tick = lead - beat * int(lead / beat)        # beats aligned with bar 1

    # -------------------------------------------------------------
    def on_hit(self, kind, pc, stick, sounds, source="key", jitter=0.0, axis=None, extra=None, board_kind=None):
        extra = extra or {}
        sounds[kind].play()
        now = time.perf_counter()
        self.flash[(stick, kind)] = now
        if self.state != "play":
            return
        t = self.song_time(pc) - self.offset
        res, note = self.judge.hit(kind, t, stick)
        if self.log:
            nt = f"{note.t:.4f}" if note else ""
            nk = ("DON" if note.kind == DON else "KA") if note else ""
            err = f"{(t - note.t) * 1000:.1f}" if note else ""
            self.log.write(f"{t:.4f},{'DON' if kind == DON else 'KA'},{stick},{source},{res or 'none'},"
                           f"{nt},{nk},{err},{self.offset * 1000:.0f},{jitter * 1000:.1f},"
                           f"{'' if axis is None else axis},{extra.get('swing', '')},{extra.get('spike', '')},"
                           f"{extra.get('peak', '')},"
                           f"{'' if board_kind is None else ('DON' if board_kind == DON else 'KA')}\n")
        if res is None:
            return
        if res in ("EARLY", "WRONG", "HALF"):
            self.feedback = (res.lower(), now)
            return
        self.feedback = ("BIG" if note is not None and note.big and res in ("GOOD", "OK") else res, now)
        if res in ("GOOD", "OK", "BAD") and note is not None and note.kind == kind:
            self.last_error = note.error
            self.err_hist = (self.err_hist + [(note.error, now)])[-30:]
        if res in ("GOOD", "OK"):
            col = GOLD if res == "GOOD" or note.big else WHITE
            self.effects.append({"type": "burst", "t0": now, "color": col, "big": note.big})
            self.effects.append({"type": "fly", "t0": now, "kind": note.kind, "big": note.big})

    def update(self, sounds):
        now = time.perf_counter()
        self.effects = [e for e in self.effects if now - e["t0"] < 0.6]
        if self.state == "calib":
            t = now - self.calib_t0
            if t >= CALIB_SEND and not self.calib_sent:
                self.calib_sent = True
                if self.ble:
                    self.ble.calibrate()
            if t >= CALIB_TIME:
                self.state = "learn"
                self.learn_kind = DON
            return
        if self.state == "ready":
            if now - self.calib_t0 >= READY_TIME:
                self.begin()
            return
        if self.state != "play":
            return
        t = self.song_time()
        if self.has_music and not self.music_started and t >= 0:
            pygame.mixer.music.play()
            self.start = time.perf_counter()   # song time 0 = the moment the music starts
            self.music_started = True
            t = 0.0
        # metronome
        if self.next_tick is not None and t >= self.next_tick:
            if self.click and self.next_tick <= self.chart.length:
                sounds["tick"].play()
            self.next_tick += self.chart.beat
        for _ in self.judge.update(t - self.offset - GRACE):
            self.feedback = ("MISS", now)
        if t > self.chart.length + 0.5 and self.judge.finished:
            self.state = "result"
            self.close_log()
            if self.has_music:
                pygame.mixer.music.fadeout(2500)

    def gauge(self):
        c = self.judge.counts
        n = len(self.chart.notes) or 1
        return min(1.0, (c["GOOD"] + 0.5 * c["OK"]) / n)


# ---------------------------------------------------------------- drawing
class Renderer:
    def __init__(self, fonts):
        self.f = fonts
        self.bg = pygame.Surface((W, H))
        for y in range(H):
            pygame.draw.line(self.bg, mix(BG_TOP, BG_BOT, y / H), (0, y), (W, y))
        # faint diagonal stripes in the header
        self.stripes = pygame.Surface((W + 80, 120), pygame.SRCALPHA)
        for x in range(-120, W + 200, 40):
            pygame.draw.polygon(self.stripes, (190, 120, 70, 14), [(x, 0), (x + 18, 0), (x - 102, 120), (x - 120, 120)])
        self.glow = {k: glow_sprite(c, 90) for k, c in KIND_COLOR.items()}
        self.glow_gold = glow_sprite(GOLD, 110)
        self.cache = {}
        self.row_rects = []                   # song list rows on the title screen (for clicks)

    def txt(self, font, s, color):
        key = (font, s, color)
        img = self.cache.get(key)
        if img is None:
            if len(self.cache) > 400:
                self.cache.clear()
            img = self.cache[key] = self.f[font].render(s, True, color)
        return img

    def blit(self, screen, font, s, color, alpha=255, **pos):
        img = self.txt(font, s, color)
        if alpha < 255:
            img = img.copy()
            img.set_alpha(alpha)
        r = img.get_rect(**pos)
        screen.blit(img, r)
        return r

    # ------------------------------------------------------------
    def draw(self, screen, g, ble):
        now = time.perf_counter()
        screen.blit(self.bg, (0, 0))
        screen.blit(self.stripes, (-((now * 20) % 40) - 40, 0))
        if g.state == "title":
            self.title(screen, g, ble, now)
        else:
            self.play(screen, g, ble, now)
            if g.state == "result":
                self.result(screen, g)
            elif g.state in ("calib", "learn", "ready"):
                self.calib(screen, g, now)
        self.status(screen, g, ble)

    # ------------------------------------------------------------ pieces
    def drum(self, screen, g, now, center, r=70):
        """The drum on the left: inner skin = DON, outer rim = KA, left half = left stick."""
        cx, cy = center
        aa_circle(screen, (62, 36, 24), center, r + 10)
        aa_circle(screen, (120, 72, 40), center, r + 6)          # wooden body
        for side, stick in ((-1, 0), (1, 1)):
            ka_age = now - g.flash.get((stick, KA), -9)
            don_age = now - g.flash.get((stick, DON), -9)
            rim = mix(BLUE, (132, 104, 92), ka_age / 0.15) if ka_age < 0.15 else (132, 104, 92)
            skin = mix(RED, CREAM, don_age / 0.15) if don_age < 0.15 else CREAM
            ring_half(screen, rim, center, r, r - 16, side)
            ring_half(screen, skin, center, r - 18, 0, side)
        pygame.draw.line(screen, (62, 36, 24), (cx, cy - r), (cx, cy + r), 3)
        aa_circle(screen, (62, 36, 24), center, r - 17, 2)

    def lane(self, screen, g, now):
        top = LANE_Y - LANE_H // 2
        pygame.draw.rect(screen, LANE, (LEFT_W, top, W - LEFT_W, LANE_H))
        pygame.draw.rect(screen, LANE_DARK, (LEFT_W, top + LANE_H - 22, W - LEFT_W, 22))
        pygame.draw.line(screen, LANE_EDGE, (LEFT_W, top), (W, top), 3)
        pygame.draw.line(screen, LANE_EDGE, (LEFT_W, top + LANE_H), (W, top + LANE_H), 3)
        # hit glow at the judgment circle
        for (stick, kind), t0 in g.flash.items():
            age = now - t0
            if 0 <= age < 0.18:
                s = self.glow[kind].copy()
                s.set_alpha(int(255 * (1 - age / 0.18)))
                screen.blit(s, s.get_rect(center=(JUDGE_X, LANE_Y)))
        aa_circle(screen, (78, 48, 34), (JUDGE_X, LANE_Y), 38)
        aa_circle(screen, (255, 236, 206), (JUDGE_X, LANE_Y), 54, 3)
        aa_circle(screen, (170, 124, 96), (JUDGE_X, LANE_Y), 38, 2)

    def notes(self, screen, g, now):
        t = g.song_time() - g.offset
        speed = PX_PER_BEAT * g.chart.bpm / 60.0             # px/s
        clip = screen.get_clip()
        screen.set_clip((LEFT_W, 0, W - LEFT_W, H))
        for bt in g.bar_times:                                # bar lines
            x = JUDGE_X + (bt - t) * speed
            if LEFT_W < x < W:
                pygame.draw.line(screen, (146, 102, 78), (int(x), LANE_Y - LANE_H // 2 + 4),
                                 (int(x), LANE_Y + LANE_H // 2 - 4), 2)
        for n in reversed(g.chart.notes):
            if n.judged and n.judged != "MISS":
                continue
            x = JUDGE_X + (n.t - t) * speed
            if x < LEFT_W - 60 or x > W + 60:
                continue
            draw_note(screen, x, LANE_Y, n.kind, n.big, dim=bool(n.judged))
        screen.set_clip(clip)

    def effects(self, screen, g, now):
        for e in g.effects:
            age = now - e["t0"]
            if e["type"] == "burst" and age < 0.3:
                k = age / 0.3
                r = int((52 if not e["big"] else 64) + 50 * k)
                s = pygame.Surface((2 * r + 8, 2 * r + 8), pygame.SRCALPHA)
                pygame.draw.circle(s, (*e["color"], int(230 * (1 - k))), (r + 4, r + 4), r, 5)
                screen.blit(s, s.get_rect(center=(JUDGE_X, LANE_Y)))
                if age < 0.15 and e["color"] == GOLD:
                    gl = self.glow_gold.copy()
                    gl.set_alpha(int(200 * (1 - age / 0.15)))
                    screen.blit(gl, gl.get_rect(center=(JUDGE_X, LANE_Y)))
            elif e["type"] == "fly" and age < 0.45:
                k = age / 0.45                                 # arc from the circle to the gauge end
                gx, gw = LEFT_W + 10, W - LEFT_W - 80
                x0, y0, x1, y1 = JUDGE_X, LANE_Y, gx + max(20, int(gw * g.gauge())), 95
                cx, cy = (x0 + x1) / 2, LANE_Y - 230
                x = (1 - k) ** 2 * x0 + 2 * (1 - k) * k * cx + k * k * x1
                y = (1 - k) ** 2 * y0 + 2 * (1 - k) * k * cy + k * k * y1
                draw_note(screen, x, y, e["kind"], e["big"], scale=1 - 0.45 * k)

    def judgement_text(self, screen, g, now):
        key, shown = g.feedback
        age = now - shown
        if not key or age > 0.5:
            return
        label, col = RESULT_TEXT.get(key, (key, INK))
        if not self.f["has_cjk"]:
            label = key
        font = "l" if key in ("GOOD", "OK", "BAD", "BIG") else "m"
        rise = 14 * max(0.0, 1 - age / 0.08)
        alpha = 255 if age < 0.35 else int(255 * (1 - (age - 0.35) / 0.15))
        self.blit(screen, font, label, col, alpha=alpha, center=(JUDGE_X, LANE_Y - 104 + rise))

    def header(self, screen, g, now):
        self.blit(screen, "xs", "AirTaiko", AMBER, topleft=(24, 16))
        self.blit(screen, "m", g.chart.title, INK, topleft=(24, 36))
        self.blit(screen, "num_l", f"{g.judge.score:,}", INK, topright=(W - 28, 8))
        # gauge
        x, y, w, h = LEFT_W + 10, 84, W - LEFT_W - 80, 22
        rounded(screen, (236, 206, 172), (x - 3, y - 3, w + 6, h + 6), 13)
        frac = g.gauge()
        if frac > 0:
            col = GOLD if frac >= CLEAR_LINE else RED
            rounded(screen, col, (x, y, max(h, int(w * frac)), h), 11)
            pygame.draw.rect(screen, mix(col, (255, 255, 255), 0.4), (x + 8, y + 3, max(0, int(w * frac) - 16), 4),
                             border_radius=2)
        cl = x + int(w * CLEAR_LINE)
        pygame.draw.line(screen, INK, (cl, y - 6), (cl, y + h + 5), 2)
        self.blit(screen, "xs", "CLEAR", AMBER if frac >= CLEAR_LINE else GREY, midbottom=(cl, y - 6))
        # song progress (thin line on top)
        if g.start is not None:
            p = min(1.0, max(0.0, g.song_time() / g.chart.length))
            pygame.draw.rect(screen, (236, 206, 172), (0, 0, W, 4))
            pygame.draw.rect(screen, AMBER, (0, 0, int(W * p), 4))

    def combo(self, screen, g):
        c = g.judge.combo
        if c >= 2:
            col = GOLD if c >= 10 else WHITE
            aa_circle(screen, (78, 48, 34), DRUM_C, 42)
            aa_circle(screen, col, DRUM_C, 42, 2)
            self.blit(screen, "num_m", str(c), col, center=(DRUM_C[0], DRUM_C[1] - 6))
            self.blit(screen, "xs", "COMBO", CREAM, center=(DRUM_C[0], DRUM_C[1] + 22))

    def sticks(self, screen, ble, y, cx=DRUM_C[0]):
        st = ble.stick_state() if ble else {"L": None, "R": None}
        for i, k in enumerate(("L", "R")):
            x = cx - 52 + i * 104
            s = st[k]
            col = GREEN if s else (RED if s is False else DIM)
            aa_circle(screen, col, (x - 30, y), 6)
            label = {True: "已連線", False: "斷線", None: "未連線"}[s] if self.f["has_cjk"] else ""
            self.blit(screen, "xs", f"{k} {label}", GREY if s is None else INK, midleft=(x - 18, y))

    def error_meter(self, screen, g, now):
        """Where the recent hits landed: left = early, right = late."""
        cx, y, half = W - 250, LANE_Y + LANE_H // 2 + 58, 190
        scale = half / 0.13                                     # +-130 ms over the width
        rounded(screen, PANEL, (cx - half - 10, y - 18, 2 * half + 20, 36), 10)
        pygame.draw.rect(screen, (240, 222, 200), (cx - int(0.10 * scale), y - 6, int(0.20 * scale), 12), border_radius=4)
        pygame.draw.rect(screen, (252, 206, 120), (cx - int(0.05 * scale), y - 6, int(0.10 * scale), 12), border_radius=4)
        pygame.draw.line(screen, INK, (cx, y - 12), (cx, y + 12), 2)
        for err, t0 in g.err_hist:
            age = now - t0
            if age > 6:
                continue
            x = cx + max(-half, min(half, err * scale))
            a = int(255 * max(0.15, 1 - age / 6))
            s = pygame.Surface((4, 26), pygame.SRCALPHA)
            s.fill((*(AMBER if abs(err) <= 0.05 else GREY), a))
            screen.blit(s, (int(x) - 2, y - 13))
        if self.f["has_cjk"]:
            self.blit(screen, "xs", "早", GREY, midright=(cx - half - 18, y))
            self.blit(screen, "xs", "晚", GREY, midleft=(cx + half + 18, y))
        if g.judge.errors:
            self.blit(screen, "xs", f"平均 {g.judge.mean_error_ms():+.0f} ms" if self.f["has_cjk"] else
                      f"mean {g.judge.mean_error_ms():+.0f} ms", GREY, midtop=(cx, y + 22))

    def counts(self, screen, g):
        c = g.judge.counts
        items = [("良", "GOOD", AMBER), ("可", "OK", INK), ("不可", "BAD", GREY), ("MISS", "MISS", DIM)]
        x, y = LEFT_W + 20, LANE_Y + LANE_H // 2 + 30
        for zh, key, col in items:
            rounded(screen, PANEL, (x, y, 104, 56), 10)
            self.blit(screen, "xs", zh if self.f["has_cjk"] else key, col, topleft=(x + 12, y + 6))
            self.blit(screen, "num_m", str(c[key]), INK, bottomright=(x + 94, y + 54))
            x += 114
        if c["EARLY"] or c["WRONG"]:
            s = (f"忽略：太早 {c['EARLY']}　打錯鼓 {c['WRONG']}" if self.f["has_cjk"]
                 else f"ignored: early {c['EARLY']}  wrong {c['WRONG']}")
            self.blit(screen, "xs", s, DIM, topleft=(LEFT_W + 20, y + 64))

    def countdown(self, screen, g):
        if not g.chart.notes:
            return
        t = g.song_time() - g.offset
        beats = (g.chart.notes[0].t - t) / g.chart.beat
        if 0 < beats <= 4:
            k = math.ceil(beats)
            label = "READY" if k == 4 else str(k)
            frac = k - beats                                     # 0 -> 1 within the beat
            alpha = int(255 * (1 - frac) ** 0.5)
            self.blit(screen, "num_m" if k == 4 else "num_l", label, GOLD, alpha=alpha, center=(JUDGE_X, LANE_Y))

    # ------------------------------------------------------------ screens
    def play(self, screen, g, ble, now):
        self.header(screen, g, now)
        rounded(screen, PANEL_EDGE, (12, LANE_Y - LANE_H // 2 - 28, LEFT_W - 24, LANE_H + 56), 20)
        rounded(screen, PANEL, (14, LANE_Y - LANE_H // 2 - 26, LEFT_W - 28, LANE_H + 52), 18)
        self.lane(screen, g, now)
        self.drum(screen, g, now, DRUM_C)
        if g.state == "play":
            self.notes(screen, g, now)
            self.effects(screen, g, now)
            self.combo(screen, g)
            self.judgement_text(screen, g, now)
            self.countdown(screen, g)
        self.sticks(screen, ble, LANE_Y + LANE_H // 2 + 50)
        self.counts(screen, g)
        self.error_meter(screen, g, now)

    def title(self, screen, g, ble, now):
        cjk = self.f["has_cjk"]
        self.drum(screen, g, now, (W // 2 - 300, 106), r=58)
        self.blit(screen, "num_xl", "AirTaiko", INK, midleft=(W // 2 - 210, 90))
        self.blit(screen, "s", "空氣太鼓：拿起鼓棒，對著空氣敲" if cjk else "air drumming with two STM32 sticks",
                  AMBER, midleft=(W // 2 - 205, 148))
        # song list: at most 4 rows, scrolls with the selection; rows can be clicked
        x, y, w = W // 2 - 330, 190, 660
        self.blit(screen, "s", "選歌（↑ ↓ 或用滑鼠點）" if cjk else "songs (UP / DOWN or click)", GREY, topleft=(x, y))
        y += 34
        rows = 4
        i_sel = g.charts.index(g.chart_path)
        first = min(max(0, i_sel - rows + 1), max(0, len(g.charts) - rows))
        first = min(first, i_sel)
        self.row_rects = []
        for path in g.charts[first:first + rows]:
            sel = path == g.chart_path
            try:
                ch = load(path)
                name, info = ch.title, f"{ch.bpm:.0f} BPM · {len(ch.notes)} notes"
                if ch.audio:
                    name = "♪ " + name
            except Exception:  # noqa: BLE001
                name, info = os.path.basename(path), "?"
            rect = pygame.Rect(x, y, w, 46)
            self.row_rects.append((rect, path))
            rounded(screen, (255, 228, 176) if sel else PANEL, tuple(rect), 12)
            if sel:
                pygame.draw.rect(screen, AMBER, rect, 2, border_radius=12)
            self.blit(screen, "m", name, INK if sel else GREY, midleft=(x + 22, y + 23))
            self.blit(screen, "s", info, AMBER if sel else DIM, midright=(x + w - 22, y + 23))
            y += 52
        if len(g.charts) > rows:                                   # scroll hint
            self.blit(screen, "xs", f"{i_sel + 1} / {len(g.charts)}", DIM, topright=(x + w, 196))
        y = 190 + 34 + rows * 52 - 14
        blink = 0.55 + 0.45 * math.sin(now * 4)
        self.blit(screen, "m", "按 空白鍵 開始" if cjk else "SPACE to start", mix(BG_BOT, AMBER, blink),
                  midtop=(W // 2, y + 10))
        self.blit(screen, "xs", "先揮揮看鼓棒：上面的鼓會亮（紅＝咚、藍＝咔，左半邊＝左手）　左右手相反按 S 對調" if cjk else
                  "swing the sticks: the drum lights up (red = DON, blue = KA)", GREY, midtop=(W // 2, y + 46))
        self.sticks(screen, ble, H - 52, W // 2)

    def result(self, screen, g):
        j = g.judge
        cjk = self.f["has_cjk"]
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((255, 240, 220, 180))
        screen.blit(shade, (0, 0))
        pw, ph = 820, 420
        px, py = (W - pw) // 2, (H - ph) // 2 - 10
        rounded(screen, PANEL, (px, py, pw, ph), 22)
        pygame.draw.rect(screen, LANE_EDGE, (px, py, pw, ph), 2, border_radius=22)

        acc = j.accuracy()
        rank, rcol = (("S", AMBER) if acc >= 0.95 else ("A", RED) if acc >= 0.85 else
                      ("B", BLUE) if acc >= 0.70 else ("C", GREY))
        clear = g.gauge() >= CLEAR_LINE
        self.blit(screen, "s", g.chart.title, GREY, topleft=(px + 36, py + 26))
        self.blit(screen, "l", ("通關！" if clear else "未通關") if cjk else ("CLEAR!" if clear else "FAILED"),
                  AMBER if clear else GREY, topleft=(px + 36, py + 54))
        aa_circle(screen, (255, 242, 222), (px + 140, py + 230), 86)
        aa_circle(screen, rcol, (px + 140, py + 230), 86, 4)
        self.blit(screen, "num_xl", rank, rcol, center=(px + 140, py + 226))
        self.blit(screen, "xs", f"{100 * acc:.1f} %", GREY, center=(px + 140, py + 338))

        x0 = px + 290
        self.blit(screen, "num_l", f"{j.score:,}", INK, topleft=(x0, py + 46))
        total = len(g.chart.notes) or 1
        rows = [("良", "GOOD", AMBER), ("可", "OK", INK), ("不可", "BAD", GREY), ("MISS", "MISS", DIM)]
        y = py + 130
        for zh, key, col in rows:
            n = j.counts[key]
            self.blit(screen, "s", zh if cjk else key, col, midleft=(x0, y + 12))
            pygame.draw.rect(screen, (242, 224, 202), (x0 + 80, y + 4, 300, 16), border_radius=8)
            if n:
                pygame.draw.rect(screen, col, (x0 + 80, y + 4, max(16, int(300 * n / total)), 16), border_radius=8)
            self.blit(screen, "num_s", str(n), INK, midright=(x0 + 460, y + 12))
            y += 36
        stats = (f"最大連擊 {j.max_combo}　　大音符 {j.big_bonus}　　忽略：太早 {j.counts['EARLY']}、打錯鼓 {j.counts['WRONG']}"
                 if cjk else f"max combo {j.max_combo}   big {j.big_bonus}   early {j.counts['EARLY']}   wrong {j.counts['WRONG']}")
        self.blit(screen, "xs", stats, GREY, topleft=(x0, y + 8))
        if j.errors:
            e = j.mean_error_ms()
            hint = (f"平均打{'晚' if e > 0 else '早'} {abs(e):.0f} ms → 建議 offset {g.offset * 1000 + e:+.0f} ms（[ ] 調整）"
                    if cjk else f"on average {abs(e):.0f} ms {'late' if e > 0 else 'early'} -> try offset "
                                f"{g.offset * 1000 + e:+.0f} ms (keys [ ])")
            self.blit(screen, "xs", hint, AMBER, topleft=(x0, y + 34))
        self.blit(screen, "s", "空白鍵 再玩一次　　Backspace 選歌　　ESC 離開" if cjk else
                  "SPACE again    BACKSPACE songs    ESC quit", GREY, midbottom=(W // 2, py + ph - 20))

    def calib(self, screen, g, now):
        """Calibration before a song: hold still -> 5 x DON -> 5 x KA -> ready."""
        cjk = self.f["has_cjk"]
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((255, 240, 220, 190))
        screen.blit(shade, (0, 0))
        pw, ph = 680, 270
        px, py = (W - pw) // 2, (H - ph) // 2 - 10
        rounded(screen, PANEL, (px, py, pw, ph), 22)
        pygame.draw.rect(screen, LANE_EDGE, (px, py, pw, ph), 2, border_radius=22)
        steps = ["靜止", "咚 ×5", "咔 ×5"] if cjk else ["still", "DON x5", "KA x5"]
        cur = {"calib": 0, "learn": 1 if g.learn_kind == DON else 2, "ready": 3}[g.state]
        for i, name in enumerate(steps):                       # step indicator on top
            x = W // 2 + (i - 1) * 150
            col = AMBER if i == cur else (GREEN if i < cur else DIM)
            aa_circle(screen, col, (x - 40, py + 30), 7)
            self.blit(screen, "xs", name, INK if i == cur else GREY, midleft=(x - 28, py + 30))

        if g.state == "calib":
            t = now - g.calib_t0
            self.blit(screen, "l", "拿好鼓棒，擺好準備姿勢" if cjk else "Hold the sticks still",
                      INK, midtop=(W // 2, py + 70))
            self.blit(screen, "s", "不要動，鼓棒正在校正「上面」的方向" if cjk else "calibrating which way is up",
                      GREY, midtop=(W // 2, py + 136))
            bx, by, bw = px + 80, py + 200, pw - 160
            pygame.draw.rect(screen, (242, 224, 202), (bx, by, bw, 16), border_radius=8)
            pygame.draw.rect(screen, AMBER, (bx, by, max(16, int(bw * min(1.0, t / CALIB_TIME))), 16),
                             border_radius=8)
        elif g.state == "learn":
            kind = g.learn_kind
            col = KIND_COLOR[kind]
            draw_note(screen, px + 92, py + 112, kind, big=True)
            title = (f"請打 {KIND_NAME[kind]}  ×{N_LEARN}" if cjk else
                     f"Hit {'DON' if kind == DON else 'KA'} x{N_LEARN}")
            self.blit(screen, "l", title, col, midleft=(px + 160, py + 96))
            self.blit(screen, "s", "照你平常的打法，每支鼓棒各打 5 下" if cjk else "your usual way, 5 times with each stick",
                      GREY, midleft=(px + 162, py + 146))
            for i, stick in enumerate(g.learn_sticks()):          # progress dots per stick
                y = py + 194 + i * 34
                self.blit(screen, "s", "LR"[stick], INK, midleft=(px + 160, y))
                n = g.model.count(stick, kind)
                for k in range(N_LEARN):
                    aa_circle(screen, col if k < n else (236, 214, 190), (px + 205 + k * 34, y), 11)
                if n >= N_LEARN:
                    self.blit(screen, "xs", "OK", GREEN, midleft=(px + 205 + N_LEARN * 34, y))
            self.blit(screen, "xs", "空白鍵 跳過" if cjk else "SPACE skip", DIM,
                      bottomright=(px + pw - 22, py + ph - 14))
        else:
            self.blit(screen, "l", "校準完成！準備開始" if cjk else "Calibrated - get ready", AMBER,
                      midtop=(W // 2, py + 90))
            self.blit(screen, "s", "接下來的咚咔，會照你剛才的打法來判斷" if cjk else
                      "DON / KA now follow the way you just hit", GREY, midtop=(W // 2, py + 160))

    def status(self, screen, g, ble):
        pygame.draw.rect(screen, (120, 76, 52), (0, H - 34, W, 34))
        st = ble.status if ble else ("BLE 關閉（鍵盤）" if self.f["has_cjk"] else "BLE off (keyboard)")
        self.blit(screen, "xs", st, (255, 232, 204), midleft=(20, H - 17))
        right = (f"F/J 咚　D/K 咔　　offset {g.offset * 1000:+.0f} ms　　節拍器 {'開' if g.click else '關'}　　TAB 全螢幕"
                 if self.f["has_cjk"] else f"offset {g.offset * 1000:+.0f} ms   click {'on' if g.click else 'off'}")
        self.blit(screen, "xs", right, (255, 232, 204), midright=(W - 20, H - 17))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chart", default=os.path.join(HERE, "charts", "demo.txt"))
    ap.add_argument("--no-ble", action="store_true", help="keyboard only")
    ap.add_argument("--offset", type=float, default=0.0, help="timing offset [ms], subtracted from hit times")
    ap.add_argument("--no-click", action="store_true", help="no metronome")
    args = ap.parse_args()

    pygame.mixer.pre_init(44100, -16, 2, 256)     # small buffer = low sound latency
    pygame.init()
    screen = pygame.display.set_mode((W, H), pygame.SCALED | pygame.RESIZABLE)
    pygame.display.set_caption("AirTaiko")
    renderer = Renderer(make_fonts())
    sounds = make_sounds()
    clock = pygame.time.Clock()

    hits = queue.Queue()
    ble = None
    if not args.no_ble:
        ble = BleInput(hits)
        ble.start()

    game = Game(args)
    game.ble = ble
    keymap = {pygame.K_f: (DON, 0), pygame.K_j: (DON, 1), pygame.K_d: (KA, 0), pygame.K_k: (KA, 1)}

    running = True
    while running:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1 and game.state == "title":
                for rect, path in renderer.row_rects:          # click a song: select; click it again: start
                    if rect.collidepoint(ev.pos):
                        if path == game.chart_path:
                            game.prepare(ble)
                        else:
                            game.chart_path = path
                            game.new_song()
                        break
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE:
                    running = False
                elif ev.key == pygame.K_SPACE and game.state in ("title", "result"):
                    game.prepare(ble)
                elif ev.key == pygame.K_SPACE and game.state == "learn":
                    game.begin()                     # skip: sticks without a model use the board's answer
                elif ev.key == pygame.K_BACKSPACE and game.state in ("result", "play", "calib", "learn", "ready"):
                    game.close_log()
                    game.state = "title"
                    game.new_song()
                elif ev.key in (pygame.K_UP, pygame.K_DOWN) and game.state == "title":
                    game.select(-1 if ev.key == pygame.K_UP else 1)
                elif ev.key == pygame.K_s and ble and game.state != "play":
                    ble.swap()
                elif ev.key == pygame.K_TAB:
                    pygame.display.toggle_fullscreen()
                elif ev.key == pygame.K_LEFTBRACKET:
                    game.offset -= 0.005
                elif ev.key == pygame.K_RIGHTBRACKET:
                    game.offset += 0.005
                elif ev.key == pygame.K_c:
                    game.click = not game.click
                elif ev.key in keymap:
                    kind, stick = keymap[ev.key]
                    game.on_hit(kind, time.perf_counter(), stick, sounds)

        while True:                                  # hits from the drumsticks
            try:
                stick, kind, pc, jitter, axis, extra = hits.get_nowait()
            except queue.Empty:
                break
            if game.state == "learn":                # calibration: count it as what was asked
                game.learn_hit(stick, axis, extra)
                sounds[game.learn_kind].play()
                game.flash[(stick, game.learn_kind)] = time.perf_counter()
                continue
            if game.state == "calib":                # holding still: ignore
                continue
            board_kind = kind
            kind = game.classify(stick, kind, axis, extra)
            game.on_hit(kind, pc, stick, sounds, source="ble", jitter=jitter, axis=axis, extra=extra,
                        board_kind=board_kind)

        game.update(sounds)
        renderer.draw(screen, game, ble)
        pygame.display.flip()
        clock.tick(120)

    game.close_log()
    if ble:
        ble.stop_evt.set()
    pygame.quit()


if __name__ == "__main__":
    main()
