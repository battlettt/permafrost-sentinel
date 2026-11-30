"""Forecast the season's maximum thaw depth with the Stefan equation.

Stefan: thaw depth = E * sqrt(TDD), TDD being thawing degree-days (sum of daily mean air temperatures
above 0 C) since spring. E lumps the soil's conductivity, water content and n-factor, so it is fitted to
this node's own thaw-depth estimates so far this season. The rest of the season's TDD is unknown; it is
taken from the same weather station's earlier years (only years before the forecast, never after), which
also gives the 10 to 90 % range.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

TDD_START = 91    # day of year (1 April); daily means above 0 C before this are rare at these stations
SEASON_END = 300  # day of year (27 October); thaw has stopped growing by then


@dataclass
class Forecast:
    year: int
    doy: int
    e: float          # fitted Stefan coefficient, m per sqrt(C day)
    current: float    # deepest thaw estimated so far, m
    alt: float        # forecast season maximum, m
    lo: float
    hi: float
    n_fit: int


def tdd(air: np.ndarray, doys: np.ndarray) -> np.ndarray:
    """Cumulative thawing degree-days within each year, from TDD_START."""
    out = np.zeros(len(air))
    acc, last = 0.0, None
    for i, (a, d) in enumerate(zip(air, doys)):
        if last is not None and d < last:
            acc = 0.0
        if d >= TDD_START:
            acc += max(a, 0.0)
        out[i] = acc
        last = d
    return out


def remaining_tdd(air: np.ndarray, doys: np.ndarray, years: np.ndarray, target_year: int, doy: int):
    """TDD that came after `doy` in each complete earlier year of the station record."""
    cum = tdd(air, doys)
    rem = []
    for y in np.unique(years):
        if y >= target_year:
            continue
        m = years == y
        dd = doys[m]
        if dd.min() > TDD_START or dd.max() < SEASON_END:
            continue
        c = cum[m]
        rem.append(float(c[dd == min(SEASON_END, dd.max())][0] - c[dd == doy][0]))
    return np.array(rem)


def stefan_fit(depth: np.ndarray, tdd_: np.ndarray):
    m = ~np.isnan(depth) & (depth > 0.2) & (tdd_ > 0)
    if m.sum() < 5:
        return None, int(m.sum())
    s = np.sqrt(tdd_[m])
    return float(np.sum(depth[m] * s) / np.sum(s * s)), int(m.sum())


def forecast(depth: np.ndarray, censored: np.ndarray, air: np.ndarray, doys: np.ndarray, years: np.ndarray,
             year: int, doy: int, station_air=None) -> Forecast | None:
    """Forecast `year`'s maximum thaw depth on day `doy` from this node's daily estimates.

    station_air: (air, doys, years) of the whole station record for the climatology; defaults to the
    node's own series.
    """
    cum = tdd(air, doys)
    sel = (years == year) & (doys <= doy) & (doys >= 120)
    d = np.where(censored, np.nan, depth)
    e, n = stefan_fit(d[sel], cum[sel])
    if e is None:
        return None
    sa = station_air or (air, doys, years)
    rem = remaining_tdd(*sa, target_year=year, doy=doy)
    if len(rem) < 3:
        return None
    now = cum[(years == year) & (doys == doy)][0]
    cur = float(np.nanmax(depth[sel])) if np.any(~np.isnan(depth[sel])) else 0.0
    f = lambda r: max(cur, e * np.sqrt(now + max(r, 0.0)))
    return Forecast(year, doy, e, cur, f(np.median(rem)), f(np.percentile(rem, 10)), f(np.percentile(rem, 90)), n)
