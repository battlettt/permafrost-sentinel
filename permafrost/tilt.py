"""Frost-heave and thaw-settlement detection from the post's tilt.

1. Temperature compensation. The SCA3300's zero point moves with its own temperature (the datasheet
   allows up to +-15 mg, about +-0.9 degrees, over -40 to +125 C). Within one day the post does not move,
   but the box warms and cools by several degrees, so the coefficient is learned from how each hour's
   tilt departs from its day's mean as the box temperature departs from its day's mean. The seasonal
   swing, which is mixed up with real ground movement, is never used to learn it.
2. Change detection. A two-sided CUSUM on each axis's day-to-day change of the compensated daily tilt.
   Ground movement is slow and steady; noise is not.

Baseline: alarm when the raw daily tilt is more than a fixed angle from where it started.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Alarm:
    day: int
    axis: int
    direction: int     # +1 or -1
    change_deg: float  # compensated tilt change over the 30 days before the alarm


def _daily(x, n_min=12):
    nd = len(x) // 24
    r = x[:nd * 24].reshape(nd, 24, *x.shape[1:])
    n = np.sum(~np.isnan(r), axis=1)
    with np.errstate(all="ignore"):
        m = np.nansum(r, axis=1) / n
    m[n < n_min] = np.nan
    return m, r


def temp_coefficient(tilt: np.ndarray, box: np.ndarray, upto_day: int | None = None) -> np.ndarray:
    """deg per C for each axis, from within-day departures only."""
    td, tr = _daily(tilt)
    bd, br = _daily(box)
    if upto_day is not None:
        tr, br, td, bd = tr[:upto_day], br[:upto_day], td[:upto_day], bd[:upto_day]
    dt_ = br - bd[:, None]
    out = np.zeros(tilt.shape[1])
    for a in range(tilt.shape[1]):
        dy = tr[:, :, a] - td[:, None, a]
        m = ~np.isnan(dy) & ~np.isnan(dt_)
        den = np.sum(dt_[m] ** 2)
        out[a] = np.sum(dt_[m] * dy[m]) / den if den > 0 else 0.0
    return out


def compensated_daily(tilt: np.ndarray, box: np.ndarray, coef: np.ndarray | None = None) -> np.ndarray:
    td, _ = _daily(tilt)
    bd, _ = _daily(box)
    c = temp_coefficient(tilt, box) if coef is None else coef
    return td - bd[:, None] * c[None, :]


def detect(tilt: np.ndarray, box: np.ndarray, k: float = 1.0, h: float = 15.0, refractory: int = 30,
           learn_days: int = 30, sigma_window: int = 90) -> list[Alarm]:
    """Run the detector day by day, using only data up to each day (as it would run live)."""
    td, _ = _daily(tilt)
    bd, _ = _daily(box)
    nd = len(td)
    alarms = []
    S = np.zeros((2, tilt.shape[1]))      # [+/-, axis]
    quiet_until = learn_days
    coef = None
    last = None
    incs = []
    for d in range(nd):
        if d % 7 == 0 and d >= 7:       # relearn the temperature coefficient weekly from data so far
            coef = temp_coefficient(tilt[:d * 24], box[:d * 24])
        if coef is None or np.isnan(td[d]).any() or np.isnan(bd[d]):
            continue
        x = td[d] - bd[d] * coef
        if last is None:
            last = (d, x)
            continue
        gap = d - last[0]
        inc = (x - last[1]) / np.sqrt(gap)
        last = (d, x)
        incs.append(inc)
        if len(incs) < 14:
            continue
        w = np.array(incs[-sigma_window:])
        sig = np.median(np.abs(w - np.median(w, axis=0)), axis=0) * 1.4826
        sig = np.maximum(sig, 1e-4)
        z = inc / sig
        S[0] = np.maximum(0, S[0] + z - k)
        S[1] = np.maximum(0, S[1] - z - k)
        if d < quiet_until:
            S[:] = 0
            continue
        if (S > h).any():
            sgn, ax = np.unravel_index(np.argmax(S), S.shape)
            comp = td[:, ax] - bd * coef[ax]
            past = comp[max(0, d - 30):d + 1]
            past = past[~np.isnan(past)]
            alarms.append(Alarm(d, int(ax), 1 if sgn == 0 else -1, float(past[-1] - past[0]) if len(past) > 1 else 0.0))
            S[:] = 0
            quiet_until = d + refractory
    return alarms


def threshold_baseline(tilt: np.ndarray, limit_deg: float = 0.5, ref_days: int = 14) -> list[Alarm]:
    """Alarm when raw daily tilt is more than limit_deg from its reference; re-reference after an alarm."""
    td, _ = _daily(tilt)
    alarms, ref = [], None
    for d in range(len(td)):
        if np.isnan(td[d]).any():
            continue
        if ref is None:
            w = td[d:d + ref_days]
            ref = np.nanmedian(w, axis=0)
            continue
        dev = td[d] - ref
        if np.hypot(*dev) > limit_deg:
            ax = int(np.argmax(np.abs(dev)))
            alarms.append(Alarm(d, ax, int(np.sign(dev[ax])), float(np.hypot(*dev))))
            ref = td[d]
    return alarms


def score(alarms: list[Alarm], events, n_days: int, grace_days: int = 30):
    """(detected events, delays in days, false alarms). Events are sim.Event with hour indices."""
    wins = [(e.start // 24, (e.start + e.hours) // 24 + grace_days) for e in events]
    det, delays, used = 0, [], set()
    for i, (s, e) in enumerate(wins):
        hit = [a for a in alarms if s <= a.day <= e]
        if hit:
            det += 1
            delays.append(hit[0].day - s)
            used |= {id(a) for a in hit}
    false = sum(1 for a in alarms if id(a) not in used and not any(s <= a.day <= e for s, e in wins))
    return det, delays, false
