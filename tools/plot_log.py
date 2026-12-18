#!/usr/bin/env python3
"""
AirTaiko - plot a recording from serial_logger.py to choose the hit threshold.

    python3 plot_log.py ../data/don_leezhi_20261119_150000.csv

Top:    gravity-removed acceleration magnitude [mg] with the threshold line
Middle: angular rate magnitude [dps]
Bottom: raw accelerometer axes [mg]
Red / blue markers: hits the board detected (DON / KA), from the _hits.csv file.
"""
import argparse
import os
import sys

try:
    import numpy as np
    import matplotlib.pyplot as plt
except ImportError:
    sys.exit("pip3 install numpy matplotlib")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--threshold", type=float, default=2500, help="threshold line [mg]")
    args = ap.parse_args()

    d = np.genfromtxt(args.csv, delimiter=",", names=True)
    if d.size == 0:
        sys.exit("empty file")
    t = (d["t_us"] - d["t_us"][0]) / 1e6
    acc = np.vstack([d["ax"], d["ay"], d["az"]]).T
    gyr = np.vstack([d["gx"], d["gy"], d["gz"]]).T / 10.0

    # same idea as the firmware: slow moving average = gravity
    g = np.zeros_like(acc)
    g[0] = acc[0]
    for i in range(1, len(acc)):
        g[i] = g[i - 1] + (acc[i] - g[i - 1]) / 128.0
    dyn = np.linalg.norm(acc - g, axis=1)

    fig, ax = plt.subplots(3, 1, sharex=True, figsize=(12, 8))
    ax[0].plot(t, dyn, lw=0.8)
    ax[0].axhline(args.threshold, color="k", ls="--", lw=0.8, label=f"threshold {args.threshold:.0f} mg")
    ax[0].set_ylabel("|a - g| [mg]")
    ax[1].plot(t, np.linalg.norm(gyr, axis=1), lw=0.8, color="tab:green")
    ax[1].set_ylabel("|w| [dps]")
    for k, name in enumerate("xyz"):
        ax[2].plot(t, acc[:, k], lw=0.6, label=f"a{name}")
    ax[2].set_ylabel("accel [mg]")
    ax[2].set_xlabel("time [s]")
    ax[2].legend(loc="upper right")

    hit_path = os.path.splitext(args.csv)[0] + "_hits.csv"
    if os.path.exists(hit_path):
        h = np.genfromtxt(hit_path, delimiter=",", names=True, dtype=None, encoding=None)
        h = np.atleast_1d(h)
        for row in h:
            th = (row["t_us"] - d["t_us"][0]) / 1e6
            c = "tab:red" if str(row["type"]) == "DON" else "tab:blue"
            for a in ax:
                a.axvline(th, color=c, lw=0.8, alpha=0.6)
        print(f"{len(h)} hits marked (red = DON, blue = KA)")

    ax[0].legend(loc="upper right")
    ax[0].set_title(os.path.basename(args.csv))
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
