"""
Per-player DON / KA model (2026-12-15).

Before every song each stick hits DON 5 times and KA 5 times. For each stick we
keep the typical (median) value of three numbers the board sends with every hit:

    axis   |cos| of the stopped rotation axis vs "up"   (DON ~0.3, KA ~0.8)
    spike  cos of the stop's acceleration vs "up"        (DON ~0.9, KA ~0.5)
    swing  |cos| of the fastest rotation axis vs "up"

During the song a hit is DON or KA depending on which of the two learned points
it is closer to. So the line between DON and KA follows each player's own way
of hitting (and even a slightly wrong "up" on the board, as long as it is the
same during calibration and the song).

Checked on 72 recorded game/stick sessions (2026-11-26 .. 12-15), using the
first 5 DONs and 5 KAs of each as calibration: board rule 87.1 % -> 93.6 %.
"""

DON, KA = 1, 2
N_LEARN = 5


def features(axis, extra):
    """(axis, spike, swing) from one BLE hit, or None if the board sent no axis."""
    extra = extra or {}
    spike = extra.get("spike")
    if axis is None or spike is None:
        return None
    swing = extra.get("swing")
    if swing is None:
        swing = axis
    return (float(axis), float(spike), float(swing))


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


class PlayerModel:
    def __init__(self):
        self.samples = {}         # (stick, kind) -> [features]
        self.centre = {}          # (stick, kind) -> features

    def reset(self):
        self.samples.clear()
        self.centre.clear()

    def count(self, stick, kind):
        return len(self.samples.get((stick, kind), []))

    def add(self, stick, kind, feats):
        """Store one calibration hit. Returns True if it was used."""
        if feats is None or self.count(stick, kind) >= N_LEARN:
            return False
        self.samples.setdefault((stick, kind), []).append(feats)
        if self.count(stick, kind) == N_LEARN:
            pts = self.samples[(stick, kind)]
            self.centre[(stick, kind)] = tuple(_median([p[i] for p in pts]) for i in range(3))
        return True

    def done(self, sticks, kind):
        return all(self.count(s, kind) >= N_LEARN for s in sticks)

    def has(self, stick):
        return (stick, DON) in self.centre and (stick, KA) in self.centre

    def classify(self, stick, feats, board_kind):
        """DON or KA for a hit of this stick; the board's own answer if we can't tell."""
        if feats is None or not self.has(stick):
            return board_kind
        d = sum((a - b) ** 2 for a, b in zip(feats, self.centre[(stick, DON)]))
        k = sum((a - b) ** 2 for a, b in zip(feats, self.centre[(stick, KA)]))
        return DON if d <= k else KA

    def describe(self, stick):
        if not self.has(stick):
            return "-"
        d, k = self.centre[(stick, DON)], self.centre[(stick, KA)]
        return (f"DON axis {d[0]:.2f} spike {d[1]:.2f} swing {d[2]:.2f} | "
                f"KA axis {k[0]:.2f} spike {k[1]:.2f} swing {k[2]:.2f}")
