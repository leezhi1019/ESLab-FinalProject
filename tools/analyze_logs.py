#!/usr/bin/env python3
"""
AirTaiko - results from the game logs (game/logs/*.csv), for the report and slides.

    python analyze_logs.py                     # reads ../game/logs, writes ../docs/figures
    python analyze_logs.py --logs DIR --out DIR

Writes:
    fig_accuracy.png   DON/KA classification accuracy for each version of the algorithm
    fig_timing.png     timing error of the hits (hit time - note time)
    fig_jitter.png     BLE delivery jitter
    fig_sessions.png   accuracy of every game session over the weeks
    summary.md         all the numbers in one table

Only hits from the drumsticks (source = ble) are used, not keyboard hits.
"""
import argparse
import csv
import glob
import os
from collections import Counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

# figures use the same fonts as the documents: Times New Roman (+ 標楷體 for any Chinese)
plt.rcParams["font.family"] = ["Times New Roman", "BiauKaiTC", "DejaVu Serif"]
plt.rcParams["mathtext.fontset"] = "stix"
plt.rcParams["axes.unicode_minus"] = False

HERE = os.path.dirname(os.path.abspath(__file__))

# versions of the detector / classifier, by log time (YYYYMMDD_HHMMSS)
VERSIONS = [
    ("20261119_000000", "v1 spike direction"),
    ("20261126_155700", "v2 fastest rotation axis"),
    ("20261126_161500", "v3 stopped rotation axis"),
    ("20261126_170900", "v4 + still-only gravity"),
    ("20261215_151500", "v5 + player calibration"),
]
COLORS = {"DON": "#e0523a", "KA": "#3ca0d6"}


def version_of(stamp):
    name = VERSIONS[0][1]
    for start, label in VERSIONS:
        if stamp >= start:
            name = label
    return name


def load(log_dir):
    rows = []
    for path in sorted(glob.glob(os.path.join(log_dir, "*.csv"))):
        base = os.path.basename(path)
        stamp = base[:15]
        try:
            with open(path, newline="") as f:
                for r in csv.DictReader(f):
                    r["_file"], r["_stamp"], r["_ver"] = base, stamp, version_of(stamp)
                    rows.append(r)
        except OSError:
            print(f"skip {base} (cannot read)")
    return rows


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def judged(rows):
    """Stick hits that were matched to a note (so we know what was meant)."""
    return [r for r in rows if r.get("source") == "ble" and r.get("note_kind") in ("DON", "KA")
            and r.get("result") in ("GOOD", "OK", "BAD", "WRONG")]


def pct(a, b):
    return 100.0 * a / b if b else float("nan")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--logs", default=os.path.join(HERE, "..", "game", "logs"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "docs", "figures"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    rows = load(args.logs)
    J = judged(rows)
    lines = ["# AirTaiko results (from the game logs)", "",
             f"{len({r['_file'] for r in rows})} game sessions, {sum(r.get('source') == 'ble' for r in rows)} stick hits, "
             f"{len(J)} of them matched to a note.", ""]

    # ---- 1. classification accuracy per version
    lines += ["## DON / KA classification accuracy", "", "| version | hits | accuracy | DON correct | KA correct |",
              "|---|---|---|---|---|"]
    labels, accs, dons, kas = [], [], [], []
    for _, ver in VERSIONS:
        h = [r for r in J if r["_ver"] == ver]
        if len(h) < 50:
            continue
        ok = sum(r["kind"] == r["note_kind"] for r in h)
        d = [r for r in h if r["note_kind"] == "DON"]
        k = [r for r in h if r["note_kind"] == "KA"]
        dc = pct(sum(r["kind"] == "DON" for r in d), len(d))
        kc = pct(sum(r["kind"] == "KA" for r in k), len(k))
        labels.append(ver)
        accs.append(pct(ok, len(h)))
        dons.append(dc)
        kas.append(kc)
        lines.append(f"| {ver} | {len(h)} | {accs[-1]:.1f} % | {dc:.1f} % | {kc:.1f} % |")
    # same hits, board rule vs player model (v5 logs keep the board's own answer)
    v5 = [r for r in J if r["_ver"] == VERSIONS[-1][1] and r.get("board_kind") in ("DON", "KA")]
    if v5:
        b = pct(sum(r["board_kind"] == r["note_kind"] for r in v5), len(v5))
        m = pct(sum(r["kind"] == r["note_kind"] for r in v5), len(v5))
        lines += ["", f"Same {len(v5)} hits of v5: the board's fixed rule would get **{b:.1f} %**, "
                      f"the per-player calibration gets **{m:.1f} %**."]

    fig, ax = plt.subplots(figsize=(8, 3.8))
    x = np.arange(len(labels))
    ax.bar(x - 0.27, accs, 0.27, label="all", color="#6b4a36")
    ax.bar(x, dons, 0.27, label="DON", color=COLORS["DON"])
    ax.bar(x + 0.27, kas, 0.27, label="KA", color=COLORS["KA"])
    for i, a in enumerate(accs):
        ax.text(i - 0.27, a + 1, f"{a:.0f}", ha="center", fontsize=8)
    ax.set_xticks(x, [l.replace(" + ", "\n+ ") for l in labels], fontsize=8)
    ax.set_ylabel("correct [%]")
    ax.set_ylim(0, 105)
    ax.set_title("DON / KA classification by algorithm version")
    ax.legend(fontsize=8, loc="lower right")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(args.out, "fig_accuracy.png"), dpi=200)
    plt.close(fig)

    # ---- 2. timing error (only hits on the right drum)
    err = np.array([f(r["error_ms"]) for r in J if r["kind"] == r["note_kind"] and f(r["error_ms"]) is not None])
    if len(err):
        q = np.percentile(err, [5, 25, 50, 75, 95])
        within50 = pct(np.sum(np.abs(err) <= 50), len(err))
        lines += ["", "## Timing (hit time - note time, right drum only)", "",
                  f"- {len(err)} hits, median **{q[2]:+.1f} ms**, middle 50 % from {q[1]:+.1f} to {q[3]:+.1f} ms, "
                  f"90 % from {q[0]:+.1f} to {q[4]:+.1f} ms",
                  f"- **{within50:.1f} %** within +-50 ms (GOOD window)"]
        fig, ax = plt.subplots(figsize=(6.5, 3.4))
        ax.axvspan(-50, 50, color="#ffd27a", alpha=0.35, label="GOOD (+-50 ms)")
        ax.axvspan(-100, -50, color="#e8e0d6", alpha=0.6, label="OK (+-100 ms)")
        ax.axvspan(50, 100, color="#e8e0d6", alpha=0.6)
        ax.hist(np.clip(err, -150, 150), bins=np.arange(-150, 152, 5), color="#6b4a36")
        ax.axvline(q[2], color="k", lw=1)
        ax.set_xlabel("hit time - note time [ms]   (negative = early)")
        ax.set_ylabel("hits")
        ax.set_title(f"Timing error, {len(err)} hits: median {q[2]:+.0f} ms, {within50:.0f} % within +-50 ms")
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(os.path.join(args.out, "fig_timing.png"), dpi=200)
        plt.close(fig)

    # ---- 3. BLE jitter (how much later than the fastest delivery a hit arrived)
    jit = np.array([f(r["jitter_ms"]) for r in rows if r.get("source") == "ble" and f(r["jitter_ms"]) is not None])
    if len(jit):
        q = np.percentile(jit, [50, 95, 99])
        lines += ["", "## BLE delivery jitter", "",
                  f"- {len(jit)} notifications: median **{q[0]:.1f} ms**, 95 % below **{q[1]:.1f} ms**, "
                  f"99 % below {q[2]:.1f} ms",
                  "- the game uses the board's own time stamp (clock sync), so this jitter does not change the judgement"]
        fig, ax = plt.subplots(figsize=(6.5, 3.2))
        ax.hist(np.clip(jit, 0, 60), bins=np.arange(0, 61, 1), color="#3ca0d6")
        ax.axvline(q[1], color="k", lw=1, ls="--")
        ax.text(q[1] + 1, ax.get_ylim()[1] * 0.8, f"95 %: {q[1]:.1f} ms", fontsize=8)
        ax.set_yscale("log")
        ax.set_xlabel("arrival delay vs. fastest delivery [ms]   (60 = 60 or more)")
        ax.set_ylabel("notifications (log)")
        ax.set_title(f"BLE jitter, {len(jit)} hits: median {q[0]:.1f} ms")
        fig.tight_layout()
        fig.savefig(os.path.join(args.out, "fig_jitter.png"), dpi=200)
        plt.close(fig)

    # ---- 4. every session over time
    sess = []
    for name in sorted({r["_file"] for r in J}):
        h = [r for r in J if r["_file"] == name]
        if len(h) >= 15:
            sess.append((name, h[0]["_ver"], pct(sum(r["kind"] == r["note_kind"] for r in h), len(h)),
                         pct(sum(r["result"] == "GOOD" for r in h), len(h))))
    if sess:
        fig, ax = plt.subplots(figsize=(7.5, 3.4))
        vers = [v for _, v in VERSIONS]
        cmap = ["#c9b8a6", "#e0a060", "#b0603a", "#6b4a36", "#2f8f4f"]
        for vi, v in enumerate(vers):
            idx = [i for i, s in enumerate(sess) if s[1] == v]
            if idx:
                ax.scatter(idx, [sess[i][2] for i in idx], s=14, color=cmap[vi], label=v)
        ax.set_xlabel("game session (in time order)")
        ax.set_ylabel("DON/KA correct [%]")
        ax.set_ylim(0, 102)
        ax.set_title("Every game session")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=7, loc="lower right")
        fig.tight_layout()
        fig.savefig(os.path.join(args.out, "fig_sessions.png"), dpi=200)
        plt.close(fig)

    # ---- 5. judgement counts of the newest version
    last = [r for r in rows if r["_ver"] == VERSIONS[-1][1] and r.get("source") == "ble"]
    if last:
        c = Counter(r["result"] for r in last)
        lines += ["", f"## Judgements, {VERSIONS[-1][1]}", "",
                  "| GOOD | OK | BAD | wrong drum (ignored) | early (ignored) | one hand on a big note |",
                  "|---|---|---|---|---|---|",
                  f"| {c['GOOD']} | {c['OK']} | {c['BAD']} | {c['WRONG']} | {c['EARLY']} | {c['HALF']} |"]

    with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nfigures written to {os.path.abspath(args.out)}")


if __name__ == "__main__":
    main()
