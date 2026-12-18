"""
AirTaiko - chart (譜面) files.

A chart is a small text file. Lines starting with '#' are settings, every other
non-empty line is ONE BAR (4 beats). The characters of a bar are spread evenly
over the bar:

    d / 1   DON          (red)
    k / 2   KA           (blue)
    D / 3   big DON      (hit with both sticks together)
    K / 4   big KA
    . / 0   rest

Example (120 BPM, a bar is 2 s):

    # title: Demo
    # bpm: 120
    # lead_in: 2.0          seconds before the first bar
    # audio: ../music/demo.ogg    (optional) music, relative to the chart file;
                                  lead_in is then the time of bar 1 IN the music
    d.d.d.d.                eight slots: DON on beats 1, 2, 3, 4
    d.k.d.k.
    dddd....                four DONs in eighth notes, then rest

The digit form is close to the TJA format used by Taiko simulators.
"""
import os
from dataclasses import dataclass, field

DON, KA = 1, 2

_CHARS = {
    "d": (DON, False), "1": (DON, False),
    "k": (KA, False),  "2": (KA, False),
    "D": (DON, True),  "3": (DON, True),
    "K": (KA, True),   "4": (KA, True),
}
_REST = set(".0_-")


@dataclass
class Note:
    t: float            # seconds from the start of the song
    kind: int           # DON or KA
    big: bool = False
    judged: str = ""    # "", "GOOD", "OK", "BAD", "MISS"
    error: float = 0.0  # hit time - note time [s] (when judged by a hit)


@dataclass
class Chart:
    title: str = "untitled"
    bpm: float = 120.0
    lead_in: float = 2.0
    audio: str = ""     # music file (absolute path after load()), "" = none
    volume: float = 0.8
    notes: list = field(default_factory=list)

    @property
    def beat(self):
        return 60.0 / self.bpm

    @property
    def length(self):
        return (self.notes[-1].t if self.notes else self.lead_in) + 2.0


def parse(text):
    ch = Chart()
    bars = []
    for raw in text.splitlines():
        line = raw.split("//")[0].strip()
        if not line:
            continue
        if line.startswith("#"):
            key, _, val = line[1:].partition(":")
            key, val = key.strip().lower(), val.strip()
            if key == "title":
                ch.title = val
            elif key == "bpm":
                ch.bpm = float(val)
            elif key in ("lead_in", "offset"):
                ch.lead_in = float(val)
            elif key == "audio":
                ch.audio = val
            elif key == "volume":
                ch.volume = float(val)
            continue
        bar = line.rstrip(",").replace(" ", "")
        if bar:
            bars.append(bar)

    bar_len = 4 * ch.beat
    for i, bar in enumerate(bars):
        n = len(bar)
        for j, c in enumerate(bar):
            if c in _CHARS:
                kind, big = _CHARS[c]
                ch.notes.append(Note(ch.lead_in + i * bar_len + j * bar_len / n, kind, big))
            elif c not in _REST:
                raise ValueError(f"bar {i + 1}: unknown character {c!r}")
    return ch


def load(path):
    with open(path, encoding="utf-8") as f:
        ch = parse(f.read())
    if ch.audio and not os.path.isabs(ch.audio):
        ch.audio = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), ch.audio))
    return ch
