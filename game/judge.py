"""
AirTaiko - judging hits against the chart (no pygame here, so it can be tested).

Windows (|hit time - note time|):
    GOOD (良)   <= 50 ms
    OK   (可)   <= 100 ms
    BAD  (不可) late by 100 - 130 ms
    MISS        the note passed more than 130 ms ago without a hit
A hit with no note within 130 ms is ignored (no penalty), like the real game.

EARLY: a hit more than 100 ms BEFORE the note does not use the note up and does
not break the combo. In the air the wind-up of a swing (lifting the stick,
pulling it to the side) is sometimes detected ~100-150 ms before the real hit;
it used to take the note as BAD so the real hit found nothing.

WRONG: the wrong drum (KA on a DON note or the reverse) within +-100 ms does not
use the note up either. Detection still sometimes reports a KA from the wind-up
or the return of a swing; the real hit right after it must still count.

Big notes (changed 2026-12-10, the team did not want one hand to count):
a big note needs BOTH sticks on the same drum within 40 ms. One stick alone
returns "HALF" and the note stays open, so the second stick can still come;
if it never does, the note becomes MISS. The timing of a big hit is the mean
of the two hits, and it scores double.
"""
from chart import DON, KA

GOOD_WIN = 0.050
OK_WIN = 0.100
BAD_WIN = 0.130
BIG_WIN = 0.040

SCORE = {"GOOD": 300, "OK": 150}


class Judge:
    def __init__(self, chart, good=GOOD_WIN, ok=OK_WIN, bad=BAD_WIN):
        self.chart = chart
        self.notes = chart.notes
        self.good, self.ok, self.bad = good, ok, bad
        self.next_idx = 0            # first note that might still be judged
        self.score = 0
        self.combo = 0
        self.max_combo = 0
        self.counts = {"GOOD": 0, "OK": 0, "BAD": 0, "MISS": 0, "EARLY": 0, "WRONG": 0}
        self.errors = []             # timing errors of GOOD/OK hits [s]
        self.big_bonus = 0
        self._half = None            # (note, stick, hit time) of a big note waiting for the 2nd stick

    # ---------------------------------------------------------------
    def update(self, now):
        """Mark notes that passed without a hit as MISS. Returns the newly missed notes.
        Call it with a little delay (now - latency allowance): a BLE hit can arrive
        a few tens of ms after it happened, and must still find its note."""
        missed = []
        while self.next_idx < len(self.notes):
            n = self.notes[self.next_idx]
            if n.judged:
                self.next_idx += 1
                continue
            if now - n.t > self.bad:
                n.judged = "MISS"
                self.counts["MISS"] += 1
                self.combo = 0
                missed.append(n)
                self.next_idx += 1
            else:
                break
        return missed

    def hit(self, kind, t, stick=0):
        """A hit of DON/KA at song time t. Returns (result, note) or (None, None)."""
        note = None
        for i in range(self.next_idx, len(self.notes)):
            n = self.notes[i]
            if n.judged or t - n.t > self.bad:   # already judged / too late for this hit
                continue
            if n.t - t > self.bad:   # notes are sorted: the rest are too far away
                break
            note = n                 # earliest note within the window
            break
        if note is None:
            return None, None

        err = t - note.t
        if err < -self.ok:
            self.counts["EARLY"] += 1
            return "EARLY", note     # too early: ignore, the note stays open
        if kind != note.kind:
            self.counts["WRONG"] += 1
            return "WRONG", note     # wrong drum: ignore, the note stays open
        if note.big:
            h = self._half
            if h is None or h[0] is not note or h[1] == stick or abs(t - h[2]) > BIG_WIN:
                self._half = (note, stick, t)
                return "HALF", note  # one stick only: wait for the other one
            self._half = None
            err = (t + h[2]) / 2 - note.t
        if abs(err) <= self.good:
            res = "GOOD"
        elif abs(err) <= self.ok:
            res = "OK"
        else:
            res = "BAD"

        note.judged, note.error = res, err
        self.counts[res] += 1
        if res in SCORE:
            self.score += SCORE[res] * (2 if note.big else 1)
            if note.big:
                self.big_bonus += 1
            self.combo += 1
            self.max_combo = max(self.max_combo, self.combo)
            self.errors.append(err)
        else:
            self.combo = 0
        return res, note

    # ---------------------------------------------------------------
    @property
    def finished(self):
        return all(n.judged for n in self.notes)

    def mean_error_ms(self):
        return 1000 * sum(self.errors) / len(self.errors) if self.errors else 0.0

    def accuracy(self):
        total = len(self.notes)
        if not total:
            return 0.0
        return (self.counts["GOOD"] + 0.5 * self.counts["OK"]) / total
