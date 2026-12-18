#!/usr/bin/env python3
"""
AirTaiko - record the raw IMU stream from one drumstick over the ST-LINK USB port.

1. Plug the board into the Mac with USB (ST-LINK port). Close any `screen` on it.
2. Run:   python3 serial_logger.py --label don_leezhi
3. Press the blue USER button once -> the board switches to LOG mode and starts
   sending samples (416 per second). Swing for a while, then press Ctrl-C.

In LOG mode the board sends each sample as a 19-byte binary frame
(0xA5 0x5A, uint32 t_us, int16 ax ay az gx gy gz, xor checksum), mixed with
normal text lines such as "#HIT,...". This script separates the two.

Output (in ../data/):
   <label>_<time>.csv        t_us,ax,ay,az,gx,gy,gz   (mg, 0.1 dps)
   <label>_<time>_hits.csv   hits the board detected while recording
"""
import argparse
import glob
import os
import struct
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial is missing:  pip3 install pyserial")

BAUD = 115200
SYNC = b"\xa5\x5a"
FRAME_LEN = 19
HEADER = "t_us,ax,ay,az,gx,gy,gz"


def find_port():
    ports = sorted(glob.glob("/dev/cu.usbmodem*")) + sorted(glob.glob("/dev/ttyACM*"))
    if not ports:
        sys.exit("No ST-LINK serial port found. Is the board plugged in?  (use --port)")
    if len(ports) > 1:
        print("Several ports found, using", ports[0], "(use --port to choose):", ports)
    return ports[0]


class StreamParser:
    """Splits the byte stream into binary sample frames and text lines."""

    def __init__(self):
        self.buf = bytearray()
        self.bad_frames = 0

    def feed(self, data):
        self.buf += data
        samples, lines = [], []
        while True:
            i = self.buf.find(SYNC)
            nl = self.buf.find(b"\n")
            # text before the next frame (or no frame at all): emit complete lines
            if nl != -1 and (i == -1 or nl < i):
                line = bytes(self.buf[:nl]).decode(errors="ignore").strip()
                del self.buf[:nl + 1]
                if line:
                    lines.append(line)
                continue
            if i == -1:
                if len(self.buf) > 4096:          # garbage without newline
                    del self.buf[:-1]
                break
            if len(self.buf) < i + FRAME_LEN:
                break                              # wait for the rest of the frame
            frame = self.buf[i:i + FRAME_LEN]
            x = 0
            for b in frame[2:18]:
                x ^= b
            if x == frame[18]:
                samples.append(struct.unpack("<Ihhhhhh", bytes(frame[2:18])))
                del self.buf[:i + FRAME_LEN]
            else:
                self.bad_frames += 1
                del self.buf[:i + 1]               # false sync, skip one byte
        return samples, lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port, e.g. /dev/cu.usbmodem1103")
    ap.add_argument("--label", default="rec", help="name for the file, e.g. don_leezhi")
    ap.add_argument("--outdir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"))
    args = ap.parse_args()

    port = args.port or find_port()
    os.makedirs(args.outdir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = os.path.join(args.outdir, f"{args.label}_{stamp}")
    raw_path, hit_path = base + ".csv", base + "_hits.csv"

    ser = serial.Serial(port, BAUD, timeout=0.2)
    print(f"Listening on {port} @ {BAUD}. Press the USER button for LOG mode. Ctrl-C to stop.")

    parser = StreamParser()
    n_rows = n_hits = 0
    t0, last_report = time.time(), time.time()
    with open(raw_path, "w") as raw, open(hit_path, "w") as hits:
        raw.write(HEADER + "\n")
        hits.write("t_us,type,peak_mg,seq\n")
        try:
            while True:
                samples, lines = parser.feed(ser.read(4096))
                for s in samples:
                    raw.write(",".join(map(str, s)) + "\n")
                n_rows += len(samples)
                for line in lines:
                    if line.startswith("#HIT,"):
                        f = line.split(",")
                        hits.write(",".join(f[1:5]) + "\n")
                        n_hits += 1
                    print("  ", line)
                if time.time() - last_report >= 5 and n_rows:
                    last_report = time.time()
                    print(f"  {n_rows} samples ({n_rows / (last_report - t0):.0f}/s), {n_hits} hits,"
                          f" {parser.bad_frames} bad frames")
        except KeyboardInterrupt:
            pass

    print(f"\nSaved {n_rows} samples -> {raw_path}")
    print(f"Saved {n_hits} hits    -> {hit_path}")
    if n_rows == 0:
        print("No samples: press the USER button so the board is in LOG mode.")


if __name__ == "__main__":
    main()
