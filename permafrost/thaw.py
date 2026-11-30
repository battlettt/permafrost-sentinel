"""Thaw depth (depth of the 0 C isotherm) from five probe temperatures."""
from __future__ import annotations

import warnings

import numpy as np

from .sim import DEPTHS


def raw_daily(temps: np.ndarray) -> np.ndarray:
    """Daily mean of whatever arrived, with no checks at all (what a naive dashboard shows)."""
    nd = temps.shape[0] // 24
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmean(temps[:nd * 24].reshape(nd, 24, -1), axis=1)


def naive(daily: np.ndarray) -> np.ndarray:
    """Baseline: depth of the deepest probe reading above 0 C, else 0."""
    out = np.zeros(len(daily))
    for d, row in enumerate(daily):
        pos = np.flatnonzero(row > 0)
        out[d] = DEPTHS[pos[-1]] if len(pos) else 0.0
    return out


def estimate(daily: np.ndarray, surface: np.ndarray | None = None, max_extra: float = 1.0):
    """Estimated thaw depth per day and whether it is past the deepest working probe (censored).

    daily: [nd, 5] daily means of the readings that passed the fault checks (NaN where none).
    surface: [nd] a ground-surface temperature proxy (air temperature from the nearest weather station);
             used only when no probe is above 0 C or to give the top probe a neighbour above it.

    Between the deepest thawed probe and the next one down, the ground below the front sits near its
    freezing point while the thawed ground above has a near-linear gradient. So the front is placed where
    the thawed-zone gradient reaches 0 C, never deeper than straight-line interpolation to the frozen
    probe and never shallower than the thawed probe.
    """
    nd = len(daily)
    depth = np.zeros(nd)
    cens = np.zeros(nd, bool)
    for d in range(nd):
        row = daily[d]
        ok = np.flatnonzero(~np.isnan(row))
        if not len(ok):
            depth[d] = np.nan
            continue
        z, T = DEPTHS[ok], row[ok]
        ts = None if surface is None or np.isnan(surface[d]) else surface[d]
        pos = np.flatnonzero(T > 0)
        if not len(pos):
            if ts is not None and ts > 0 and T[0] < ts:
                depth[d] = z[0] * ts / (ts - T[0])
            continue
        i = pos[-1]
        # the point above the deepest thawed probe: the probe above it, or the surface proxy
        if i > 0:
            zh, th = z[i - 1], T[i - 1]
        elif ts is not None:
            zh, th = 0.0, ts
        else:
            zh, th = None, None
        zg = z[i] + T[i] * (z[i] - zh) / (th - T[i]) if zh is not None and th > T[i] else None
        if i == len(z) - 1:
            cens[d] = True
            depth[d] = z[i] + (min(zg - z[i], max_extra) if zg is not None else 0.0)
            continue
        zl = z[i] + T[i] / (T[i] - T[i + 1]) * (z[i + 1] - z[i])
        depth[d] = zl if zg is None else float(np.clip(zg, z[i], zl))
    return depth, cens


def season_max(depth: np.ndarray, years: np.ndarray):
    """Season maximum (the active-layer thickness) for each calendar year."""
    out = {}
    for y in np.unique(years):
        m = years == y
        v = depth[m]
        out[int(y)] = float(np.nanmax(v)) if np.any(~np.isnan(v)) else np.nan
    return out
