"""Simulated Permafrost Sentinel nodes, driven by real ECCC air temperatures.

What is real: the daily air temperatures (ECCC). What is simulated: everything underground (ground.py),
the probe readings, the post's tilt, sensor noise, sensor faults and lost radio packets.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

from . import data, ground

DEPTHS = np.array([0.25, 0.5, 1.0, 1.5, 2.0])
DISCONNECTED, POWER_ON = -127.0, 85.0
FAULT_KINDS = ("disconnect", "stuck", "drift")


@dataclass
class Event:
    kind: str          # "heave" or "settle"
    start: int         # hour index
    hours: int
    mag_deg: float
    az: float


@dataclass
class Fault:
    kind: str
    probe: int
    start: int
    hours: int
    rate: float = 0.0  # drift, C per year


@dataclass
class Node:
    station: str
    site: ground.Site
    t0: dt.date                  # day of hour 0
    air_daily: np.ndarray        # real ECCC daily mean, C
    temps: np.ndarray            # [nt, 5] what the node reports (NaN = packet lost)
    temps_clean: np.ndarray      # [nt, 5] the same readings with no faults injected
    tilt: np.ndarray             # [nt, 2] degrees, NaN = packet lost
    box_t: np.ndarray            # [nt] SCA3300 internal temperature, C
    true_temps: np.ndarray       # [nt, 5]
    true_thaw: np.ndarray        # [nt] m
    events: list = field(default_factory=list)
    faults: list = field(default_factory=list)
    offsets: np.ndarray = None   # probe calibration residual, C
    tilt_tc: np.ndarray = None   # tilt temperature coefficient, deg/C

    @property
    def days(self):
        return len(self.true_thaw) // 24

    def date(self, day: int) -> dt.date:
        return self.t0 + dt.timedelta(days=day)


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def box_temperature(air_h: np.ndarray, t0: dt.date) -> np.ndarray:
    """Box sits in the sun on a post: air plus solar gain that is zero in the polar night."""
    n = len(air_h)
    h = np.arange(n)
    doy = np.array([(t0 + dt.timedelta(days=int(d))).timetuple().tm_yday for d in h // 24])
    sun = np.clip(np.sin(2 * np.pi * (doy - 80) / 365), 0, 1)
    gain = 6.0 * sun * np.clip(np.cos(2 * np.pi * ((h % 24) - 13) / 24), 0, 1)
    return air_h + gain


def simulate(station: str = "inuvik", years=None, n_sites: int = 4, seed: int = 0, faults: bool = True,
             events: bool = True, packet_loss: float = 0.02, spinup_years: int = 4) -> list[Node]:
    rng = np.random.default_rng(seed)
    d = data.station(station)
    ys = d.years() if years is None else list(years)
    first = [i for i, x in enumerate(d.dates) if x.year == ys[0]][0]
    last = [i for i, x in enumerate(d.dates) if x.year == ys[-1]][-1]
    air_h = data.hourly(d)[first * 24:(last + 1) * 24]
    air_d = d.mean[first:last + 1]
    t0 = d.dates[first]
    # spin-up: the station's mean annual cycle, repeated
    doy = np.array([x.timetuple().tm_yday - 1 for x in d.dates])
    clim = ground.climatology(d.mean, doy)
    spin = np.repeat(np.tile(clim[:365], spinup_years), 24)
    sites = [ground.Site.random(rng) for _ in range(n_sites)]
    true_t, thaw, _ = ground.run(air_h, sites, depths=DEPTHS, spinup_air=spin)
    box = box_temperature(air_h, t0)
    nt = len(air_h)
    nodes = []
    for v, s in enumerate(sites):
        off = rng.normal(0, 0.05, 5)                     # left over after the ice-bath calibration
        raw = true_t[v] + off + rng.normal(0, 0.02, (nt, 5))
        flist = []
        clean = np.round(raw * 16) / 16
        if faults:
            for yi in range(len(ys)):
                if rng.random() < 0.35:
                    kind = FAULT_KINDS[rng.integers(3)]
                    p = int(rng.integers(5))
                    st = yi * 8760 + int(rng.integers(0, 8760 - 24 * 40))
                    hrs = int(rng.integers(3, 30) * 24) if kind == "disconnect" else int(rng.integers(10, 60) * 24) if kind == "stuck" else 8760 * 2
                    hrs = min(hrs, nt - st)
                    f = Fault(kind, p, st, hrs, rate=float(rng.uniform(1.0, 4.0)) * rng.choice([-1, 1]) if kind == "drift" else 0.0)
                    flist.append(f)
            for f in flist:
                sl = slice(f.start, f.start + f.hours)
                if f.kind == "disconnect":
                    raw[sl, f.probe] = DISCONNECTED
                elif f.kind == "stuck":
                    raw[sl, f.probe] = raw[f.start, f.probe]
                else:
                    raw[sl, f.probe] += f.rate * np.arange(f.hours) / 8760
            spikes = rng.random((nt, 5)) < 0.002
            raw[spikes] = POWER_ON
        q = np.round(raw * 16) / 16                       # DS18B20 12-bit: 1/16 C steps
        # tilt
        tc = rng.uniform(-0.005, 0.005, 2)                 # about +-0.09 mg/C, inside the datasheet's +-15 mg
        base = rng.uniform(-2, 2, 2)
        frozen = np.clip(-true_t[v][:, 1] / 5.0, 0, 1)     # how frozen the ground is at 0.5 m
        cyc_dir = rng.normal(0, 1, 2)
        cyc_dir /= np.linalg.norm(cyc_dir)
        cyc = rng.uniform(0.01, 0.04) * frozen[:, None] * cyc_dir[None, :]
        disp = np.zeros((nt, 2))
        evs = []
        if events:
            for yi in range(len(ys)):
                if rng.random() < 0.5:
                    kind = "heave" if rng.random() < 0.5 else "settle"
                    d0 = int(rng.integers(274, 334)) if kind == "heave" else int(rng.integers(190, 253))
                    st = yi * 8760 + d0 * 24
                    hrs = int(rng.integers(7, 46) * 24)
                    if st + hrs >= nt:
                        continue
                    e = Event(kind, st, hrs, float(rng.uniform(0.1, 1.0)), float(rng.uniform(0, 2 * np.pi)))
                    evs.append(e)
                    prog = _smooth((np.arange(nt) - st) / hrs)
                    disp += e.mag_deg * prog[:, None] * np.array([np.cos(e.az), np.sin(e.az)])[None, :]
        tilt = base + cyc + disp + tc[None, :] * box[:, None] + rng.normal(0, 0.005, (nt, 2))
        lost = rng.random(nt) < packet_loss
        q[lost] = np.nan
        clean[lost] = np.nan
        tilt[lost] = np.nan
        bt = box + rng.normal(0, 0.3, nt)
        bt[lost] = np.nan
        nodes.append(Node(station, s, t0, air_d, q, clean, tilt, bt, true_t[v], thaw[v], evs, flist, off, tc))
    return nodes
