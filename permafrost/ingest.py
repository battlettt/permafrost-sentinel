"""Turn a gateway's packet log into hourly series, and write simulated nodes out as packet logs.

Log format: JSON lines, one per received packet: {"t": <unix seconds when received>, "hex": "<29 bytes>"}.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass

import numpy as np

from . import packet

EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


@dataclass
class Series:
    node: int
    t0: dt.date
    temps: np.ndarray     # [nt, 5] C, NaN = nothing received
    tilt: np.ndarray      # [nt, 2] degrees
    box_t: np.ndarray     # [nt] C
    batt_mv: np.ndarray   # [nt]
    bad_crc: int
    duplicates: int


def read_log(lines, node: int | None = None) -> Series:
    recs, bad, seen, dups = [], 0, set(), 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        try:
            p = packet.decode(bytes.fromhex(r["hex"]))
        except (packet.PacketError, ValueError):
            bad += 1
            continue
        if node is not None and p.node != node:
            continue
        key = (p.node, p.seq, int(r["t"]) // 3600)
        if key in seen:              # the same packet heard twice (two gateways, or a retry)
            dups += 1
            continue
        seen.add(key)
        recs.append((float(r["t"]), p))
    if not recs:
        raise ValueError("no valid packets")
    nodes = {p.node for _, p in recs}
    if len(nodes) > 1:
        raise ValueError(f"log has nodes {sorted(nodes)}; pick one with node=")
    recs.sort(key=lambda x: x[0])
    start = dt.datetime.fromtimestamp(recs[0][0], dt.timezone.utc)
    day0 = dt.datetime(start.year, start.month, start.day, tzinfo=dt.timezone.utc)
    t0s = (day0 - EPOCH).total_seconds()
    nt = int((recs[-1][0] - t0s) // 3600) + 1
    nt = (nt + 23) // 24 * 24
    temps = np.full((nt, 5), np.nan)
    tilt = np.full((nt, 2), np.nan)
    box = np.full(nt, np.nan)
    batt = np.full(nt, np.nan)
    for t, p in recs:
        h = int((t - t0s) // 3600)
        temps[h] = [np.nan if c is None else c for c in p.temps_c]
        tilt[h] = p.tilt
        box[h] = p.box_c
        batt[h] = p.batt_mv
    return Series(recs[0][1].node, day0.date(), temps, tilt, box, batt, bad, dups)


def node_to_log(n, node_id: int = 1, batt_mv: int = 3300):
    """Packet log lines for a simulated node (lost packets are simply absent)."""
    t0 = (dt.datetime(n.t0.year, n.t0.month, n.t0.day, tzinfo=dt.timezone.utc) - EPOCH).total_seconds()
    seq = 0
    for h in range(len(n.temps)):
        seq = (seq + 1) & 0xFFFF
        if np.isnan(n.tilt[h, 0]):
            continue
        p = packet.Packet(node_id, seq, tuple(packet.temp_raw(float(c)) for c in n.temps[h]),
                          packet.acc_from_tilt(*n.tilt[h]), int(round((n.box_t[h] + 273.0) * 18.9)), batt_mv)
        yield json.dumps({"t": int(t0 + h * 3600 + 90), "hex": p.encode().hex()})


def parse_gateway_line(line: str, t: float):
    """One `PS,<hex>,<rssi>,<snr>` line from firmware/receiver as a log record, or None."""
    parts = line.strip().split(",")
    if len(parts) < 2 or parts[0] != "PS":
        return None
    rec = {"t": int(t), "hex": parts[1]}
    if len(parts) >= 4:
        rec["rssi"], rec["snr"] = float(parts[2]), float(parts[3])
    return rec


def listen(port: str, out: str, baud: int = 115200):
    """Read the test gateway over USB and append each packet to a JSON-lines log, stamped with this
    computer's clock. Needs pyserial (pip install "permafrost-sentinel[gateway]")."""
    import time
    import serial
    with serial.Serial(port, baud, timeout=5) as ser, open(out, "a") as fh:
        while True:
            line = ser.readline().decode("ascii", "replace")
            rec = parse_gateway_line(line, time.time())
            if rec is None:
                continue
            try:
                p = packet.decode(bytes.fromhex(rec["hex"]))
                print(f"node {p.node} seq {p.seq}: {p.temps_c} C, tilt {p.tilt[0]:.3f} {p.tilt[1]:.3f}, "
                      f"battery {p.batt_mv} mV, RSSI {rec.get('rssi')}")
            except (packet.PacketError, ValueError) as e:
                print(f"bad packet: {e}")
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
