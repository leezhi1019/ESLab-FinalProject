#!/usr/bin/env python3
"""
AirTaiko - connect to the drumsticks over BLE and print every hit.

    python3 ble_monitor.py                 # find TAIKO-L and/or TAIKO-R, print hits
    python3 ble_monitor.py --only L        # only the left stick
    python3 ble_monitor.py --ka-threshold 1500    # make KA more sensitive (no re-flash)
    python3 ble_monitor.py --ka-swing 400         # KA needs a faster swing (less false KA from shaking)
    python3 ble_monitor.py --threshold 3000 --ka-threshold 2100 --refractory 80
    python3 ble_monitor.py --log hits.csv  # also save hits to a CSV file

For each hit it prints the board time and the *arrival jitter*: how much later
than usual this notification arrived. The PC keeps the smallest
(arrival time - board time) it has seen; that is the board-clock -> PC-clock
offset of the fastest delivery. hit_time_pc = board_time + offset is what the
game should use for judging (BLE jitter removed), and
jitter = arrival - hit_time_pc shows how much the BLE link delayed this hit.

The game (game/) will reuse the TaikoLink class below.
"""
import argparse
import asyncio
import collections
import struct
import time

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "a17a0000-7a1c-4b2e-9f3d-5c6e7f8a9b00"
HIT_UUID     = "a17a0001-7a1c-4b2e-9f3d-5c6e7f8a9b00"   # notify  <BBHIH stick,type,peak_mg,t_us,seq
                                                        #         + <Bhhh axis_cos_x100, stopped w (fw 11-26)
                                                        #         + <Bb   swing_cos_x100, spike_cos_x100 (fw 11-26b)
CONFIG_UUID  = "a17a0002-7a1c-4b2e-9f3d-5c6e7f8a9b00"   # r/w     <HHBHH don_thr_mg,refractory_ms,mode,ka_thr_mg,ka_swing_dps

STICK_NAME = {0: "L", 1: "R"}
HIT_NAME = {1: "DON", 2: "KA"}


class ClockSync:
    """Maps board time (32-bit microseconds, wraps every 71 min) to PC time."""

    def __init__(self, window=200):
        self.last_us = None
        self.wraps = 0
        self.offsets = collections.deque(maxlen=window)   # recent (arrival - board) in s

    def board_seconds(self, t_us):
        if self.last_us is not None and t_us < self.last_us and self.last_us - t_us > 2**31:
            self.wraps += 1
        self.last_us = t_us
        return (self.wraps * 2**32 + t_us) / 1e6

    def update(self, t_us, arrival):
        b = self.board_seconds(t_us)
        self.offsets.append(arrival - b)
        offset = min(self.offsets)           # fastest delivery seen recently
        hit_pc = b + offset
        return hit_pc, arrival - hit_pc       # (hit time on the PC clock, jitter)


class TaikoLink:
    """One BLE drumstick. on_hit(stick, type, peak_mg, hit_pc, jitter, seq, axis, extra) is called per hit.
    extra = {"swing": fastest-rotation axis cos, "spike": signed cos of the stop vs up, "stop_w": (wx,wy,wz)}
    axis = |cos| between the swing's rotation axis and vertical (0..1, None if unknown):
    near 0 -> DON (nodding), near 1 -> KA (sideways)."""

    def __init__(self, device, on_hit, name=None):
        self.device = device
        # macOS caches the old GAP name of a board (e.g. "HW4-ACC"), so keep the
        # advertised name we found while scanning
        self.name = name or device.name
        self.on_hit = on_hit
        self.client = BleakClient(device, disconnected_callback=self._on_disconnect, timeout=20.0)
        self.last_extra = {}
        self.sync = ClockSync()
        self.last_seq = None
        self.lost = 0
        self.connected = False

    def _on_disconnect(self, _client):
        if self.connected:
            print(f"!!! {self.name} disconnected")
        self.connected = False

    def _on_notify(self, _char, data: bytearray):
        arrival = time.perf_counter()
        stick, typ, peak, t_us, seq = struct.unpack("<BBHIH", bytes(data[:10]))
        axis = None
        if len(data) >= 17:
            a = data[10]
            axis = None if a == 255 else a / 100.0
        self.last_extra = {}
        if len(data) >= 19:
            sc = data[17]
            self.last_extra = {"swing": None if sc == 255 else sc / 100.0,
                               "spike": struct.unpack("<b", bytes(data[18:19]))[0] / 100.0,
                               "stop_w": struct.unpack("<hhh", bytes(data[11:17]))}
        if self.last_seq is not None:
            gap = (seq - self.last_seq) & 0xFFFF
            if gap > 1:
                self.lost += gap - 1
        self.last_seq = seq
        hit_pc, jitter = self.sync.update(t_us, arrival)
        self.on_hit(stick, typ, peak, hit_pc, jitter, seq, axis, self.last_extra)

    async def connect(self, retries=5):
        for i in range(retries):
            try:
                await self.client.connect()
                break
            except Exception as e:          # noqa: BLE001  (retry on any BLE error)
                print(f"   connect {self.name} failed ({e}), retry {i + 1}/{retries}")
                await asyncio.sleep(1.0)
        else:
            raise RuntimeError(f"could not connect to {self.name}")
        self.connected = True
        await self.client.start_notify(HIT_UUID, self._on_notify)

    async def read_config(self):
        """Returns (don_threshold_mg, refractory_ms, mode, ka_threshold_mg, ka_swing_dps)."""
        d = bytes(await self.client.read_gatt_char(CONFIG_UUID))
        if len(d) >= 9:
            return struct.unpack("<HHBHH", d[:9])
        if len(d) >= 7:                                    # older firmware: no swing setting
            return struct.unpack("<HHBH", d[:7]) + (0,)
        thr, ref, mode = struct.unpack("<HHB", d[:5])     # oldest firmware: one threshold
        return thr, ref, mode, thr, 0

    async def write_config(self, threshold_mg, refractory_ms, mode=0, ka_threshold_mg=None, ka_swing_dps=None):
        data = struct.pack("<HHB", threshold_mg, refractory_ms, mode)
        if ka_threshold_mg is not None:
            data += struct.pack("<H", ka_threshold_mg)
            if ka_swing_dps is not None:
                data += struct.pack("<H", ka_swing_dps)
        await self.client.write_gatt_char(CONFIG_UUID, data, response=True)

    async def calibrate(self):
        """Ask the board to re-learn which way is up (firmware 2026-12-15).
        It averages the next ~0.3 s, so the stick must be held still meanwhile.
        Older firmware just ignores this 1-byte write."""
        await self.client.write_gatt_char(CONFIG_UUID, bytes([0xCA]), response=True)

    async def disconnect(self):
        if self.client.is_connected:
            await self.client.disconnect()


async def find_sticks(only=None, timeout=8.0):
    wanted = {"TAIKO-L", "TAIKO-R"}
    if only:
        wanted = {f"TAIKO-{only.upper()}"}
    print(f"Scanning for {', '.join(sorted(wanted))} ({timeout:.0f} s) ...")
    found = {}
    same_name = collections.Counter()
    devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
    for dev, adv in devices.values():
        name = adv.local_name or dev.name
        if name in wanted:
            same_name[name] += 1
            if name not in found:
                found[name] = dev
                print(f"   found {name} [{dev.address}]  RSSI {adv.rssi} dBm")
    for name, n in same_name.items():
        if n > 1:
            print(f"!!! {n} boards are called {name}. Only one is used.")
            print("    Make one of them the RIGHT stick: hold the blue USER button and press RESET.")
    return [(n, found[n]) for n in sorted(found)]


async def find_all_sticks(timeout=8.0):
    """Every advertising TAIKO-* board, strongest signal first: [(name, device, rssi)].
    Unlike find_sticks() it keeps boards with the same name (the game then decides
    which one is left and which is right)."""
    print(f"Scanning for TAIKO-* boards ({timeout:.0f} s) ...")
    devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
    out = []
    for dev, adv in devices.values():
        name = adv.local_name or dev.name
        if name and name.startswith("TAIKO-"):
            print(f"   found {name} [{dev.address}]  RSSI {adv.rssi} dBm")
            out.append((name, dev, adv.rssi))
    out.sort(key=lambda x: -x[2])
    return out


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["L", "R", "l", "r"], help="connect to one stick only")
    ap.add_argument("--threshold", type=int, help="DON threshold [mg] to write after connecting")
    ap.add_argument("--ka-threshold", type=int, help="KA threshold [mg] to write after connecting")
    ap.add_argument("--refractory", type=int, help="refractory time [ms] to write after connecting")
    ap.add_argument("--ka-swing", type=int, help="KA: minimum swing speed [dps] before the stop (0 = off)")
    ap.add_argument("--log", help="save hits to this CSV file")
    args = ap.parse_args()

    devices = await find_sticks(args.only)
    if not devices:
        print("No stick found. Is the board powered and advertising? (see its serial output)")
        return

    log = open(args.log, "w") if args.log else None
    if log:
        log.write("pc_time_s,stick,type,peak_mg,seq,jitter_ms,axis_cos,swing_cos,spike_cos\n")
    t_start = time.perf_counter()
    counts = collections.Counter()
    jitters = collections.defaultdict(list)

    def on_hit(stick, typ, peak, hit_pc, jitter, seq, axis=None, extra=None):
        extra = extra or {}
        s, h = STICK_NAME.get(stick, "?"), HIT_NAME.get(typ, "?")
        counts[(s, h)] += 1
        jitters[s].append(jitter * 1000)
        mark = "\033[91m" if typ == 1 else "\033[94m"
        print(f"{mark}[{s}] {h:3s}\033[0m  peak {peak:5d} mg  seq {seq:5d}  "
              f"t {hit_pc - t_start:8.3f} s  jitter {jitter * 1000:5.1f} ms"
              + (f"  axis {axis:.2f}" if axis is not None else "")
              + "".join(f"  {k} {extra[k]:.2f}" for k in ("swing", "spike") if extra.get(k) is not None))
        if log:
            log.write(f"{hit_pc:.6f},{s},{h},{peak},{seq},{jitter * 1000:.2f},{'' if axis is None else axis},"
                      f"{extra.get('swing', '')},{extra.get('spike', '')}\n")

    links = [TaikoLink(d, on_hit, name=n) for n, d in devices]
    for link in links:
        await link.connect()
        thr, ref, mode, ka, sw = await link.read_config()
        if args.threshold or args.ka_threshold or args.refractory or args.ka_swing is not None:
            await link.write_config(args.threshold or thr, args.refractory or ref, 0, args.ka_threshold or ka,
                                    sw if args.ka_swing is None else args.ka_swing)
            await asyncio.sleep(0.1)
            thr, ref, mode, ka, sw = await link.read_config()
        print(f">>> {link.name} connected  (DON {thr} mg, KA {ka} mg with swing > {sw} dps, "
              f"refractory {ref} ms, mode {'LOG' if mode else 'GAME'})")

    print("Swing the sticks! Ctrl-C to stop.\n")
    try:
        while any(l.connected for l in links):
            await asyncio.sleep(0.5)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        for link in links:
            await link.disconnect()
        if log:
            log.close()

    print("\nSummary:")
    for (s, h), n in sorted(counts.items()):
        print(f"   {s} {h}: {n}")
    for link in links:
        s = link.name[-1]
        j = sorted(jitters.get(s, []))
        if j:
            print(f"   {s}: jitter median {j[len(j) // 2]:.1f} ms, 95% {j[int(len(j) * 0.95) - 1 if len(j) > 1 else 0]:.1f} ms,"
                  f" lost notifications {link.lost}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
