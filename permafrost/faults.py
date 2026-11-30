"""Probe fault checks for a DS18B20 string.

Hourly rules (instant):
  * -127.0 C: the library's "device disconnected" value (no reply on the 1-Wire bus).
  * 85.0 C: the DS18B20 power-on reset value; a conversion never ran or the probe browned out.
  * outside -55 to +60 C: impossible underground.
  * stuck: the exact same 12-bit value for 7 days (168 readings). Real probes move by at least one
    1/16 C step within a week through noise alone.
Slow rule (daily):
  * drift, zero-curtain test: every autumn the thawed ground refreezes and sits at its freezing point for
    weeks. That plateau is a free calibration point: it should be at the same level every year. See
    drift_checks.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

from .sim import DEPTHS, DISCONNECTED, POWER_ON

STUCK_H = 168
DRIFT_C = 0.25
FIRST_YEAR_C = 0.4


@dataclass
class Flag:
    probe: int
    kind: str      # disconnect, power, range, stuck, drift
    hour: int      # first hour the check could raise it


def _runs(mask):
    """(start, length) of True runs."""
    m = np.concatenate([[False], mask, [False]]).astype(int)
    d = np.diff(m)
    s = np.flatnonzero(d == 1)
    e = np.flatnonzero(d == -1)
    return list(zip(s, e - s))


def hourly_checks(temps: np.ndarray):
    """Returns (valid mask [nt,5], flags)."""
    nt, npb = temps.shape
    valid = ~np.isnan(temps)
    flags = []
    for p in range(npb):
        x = temps[:, p]
        disc = x == DISCONNECTED
        pon = x == POWER_ON
        bad = (x < -55) | (x > 60)
        valid[:, p] &= ~(disc | pon | bad)
        rx = np.flatnonzero(~np.isnan(x))          # readings that arrived; lost packets do not break a run
        for kind, m in (("disconnect", disc), ("power", pon), ("range", bad & ~disc & ~pon)):
            last_end = -10 ** 9
            for s, n in _runs(m[rx]):
                if n >= 3:
                    h0 = int(rx[s])
                    if h0 - last_end > 72:                 # a new episode, not the same one after a gap
                        flags.append(Flag(p, kind, int(rx[s + 2])))
                    last_end = int(rx[s + n - 1])
        # stuck: identical consecutive values among received readings
        idx = np.flatnonzero(valid[:, p])
        if len(idx) > STUCK_H:
            v = x[idx]
            same = np.concatenate([[False], v[1:] == v[:-1]])
            for s, n in _runs(same):
                if n + 1 >= STUCK_H:
                    run = idx[s - 1:s + n]
                    valid[run, p] = False
                    flags.append(Flag(p, "stuck", int(idx[s - 1 + STUCK_H - 1])))
    return valid, flags


def daily_means(temps: np.ndarray, valid: np.ndarray, min_n: int = 6) -> np.ndarray:
    nd = temps.shape[0] // 24
    t = np.where(valid, temps, np.nan)[:nd * 24].reshape(nd, 24, -1)
    n = np.sum(~np.isnan(t), axis=1)
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore", RuntimeWarning)
        m = np.nanmean(t, axis=1)
    m[n < min_n] = np.nan
    return m


def curtains(daily: np.ndarray, t0: dt.date, min_days: int = 7):
    """Freeze-back zero-curtain plateaus: (probe, year, last day index, level C).

    A plateau is at least min_days of daily means that change by under 0.03 C a day, starting between
    mid-August and December, within 3 C of zero, and coming down from at least 0.5 C warmer in the 30 days
    before (the probe was in thawed ground). Ground below the thaw never warms like that, so its slow,
    flat readings are not mistaken for a plateau. The longest one per probe and year is kept.
    """
    nd, npb = daily.shape
    d1 = np.abs(np.diff(daily, axis=0, prepend=np.nan))
    flat = (np.abs(daily) < 3.0) & (d1 < 0.03)
    best = {}
    for p in range(npb):
        for s, n in _runs(flat[:, p]):
            if n < min_days:
                continue
            day = t0 + dt.timedelta(days=int(s))
            if day.timetuple().tm_yday < 230:
                continue
            lev = float(np.nanmedian(daily[s:s + n, p]))
            before = daily[max(0, s - 30):s, p]
            if not np.any(before > lev + 0.5):
                continue
            key = (p, day.year)
            if key not in best or n > best[key][0]:
                best[key] = (n, int(s + n - 1), lev)
    return sorted(((p, y, e, lev) for (p, y), (n, e, lev) in best.items()), key=lambda r: r[2])


def drift_checks(daily: np.ndarray, t0: dt.date):
    """A probe's freeze-back plateau sits at the soil's freezing point, which does not change from year to
    year (in the simulator it repeats within about 0.03 C). A plateau that moved more than DRIFT_C from the
    probe's own earlier plateaus, or in the first year from the other probes', means the probe drifted.
    Probes that never thaw (usually the 2.0 m one) never show a plateau, so this cannot check them."""
    flags, history, flagged = [], {}, set()
    rows = curtains(daily, t0)
    by_year = {}
    for p, y, e, lev in rows:
        by_year.setdefault(y, {})[p] = lev
    for p, y, e, lev in rows:
        if p in flagged:
            continue
        prev = history.get(p, [])
        if prev:
            bad = abs(lev - float(np.median(prev))) > DRIFT_C
        else:
            others = [v for q, v in by_year[y].items() if q != p and q not in flagged]
            bad = len(others) >= 2 and abs(lev - float(np.median(others))) > FIRST_YEAR_C
        if bad:
            flags.append(Flag(p, "drift", e * 24 + 23))
            flagged.add(p)
        else:
            history.setdefault(p, []).append(lev)
    return flags


def check(temps: np.ndarray, t0: dt.date):
    """All checks. Returns (valid mask [nt,5], daily means of valid readings [nd,5], flags)."""
    valid, flags = hourly_checks(temps)
    daily = daily_means(temps, valid)
    dflags = drift_checks(daily, t0)
    for f in dflags:
        valid[f.hour:, f.probe] = False
    flags += dflags
    daily = daily_means(temps, valid)
    return valid, daily, flags
