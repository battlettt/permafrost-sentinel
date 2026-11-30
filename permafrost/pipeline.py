"""Everything the server does with one node's hourly series."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

from . import faults, forecast, thaw, tilt
from .data import Daily


@dataclass
class Result:
    t0: dt.date
    daily: np.ndarray        # checked daily means [nd, 5]
    depth: np.ndarray        # estimated thaw depth [nd], m
    censored: np.ndarray     # thaw is past the deepest working probe
    flags: list
    alarms: list
    doys: np.ndarray
    years: np.ndarray
    air: np.ndarray

    def date(self, d):
        return self.t0 + dt.timedelta(days=int(d))


def air_for(station: Daily, t0: dt.date, nd: int) -> np.ndarray:
    """The station's daily mean air temperature on the node's days (NaN outside the record)."""
    out = np.full(nd, np.nan)
    i0 = (t0 - station.dates[0]).days
    for d in range(nd):
        j = i0 + d
        if 0 <= j < len(station.mean):
            out[d] = station.mean[j]
    return out


def analyze(temps, tilt_deg, box, t0: dt.date, air: np.ndarray) -> Result:
    valid, daily, flags = faults.check(temps, t0)
    nd = len(daily)
    depth, cens = thaw.estimate(daily, air[:nd])
    alarms = tilt.detect(tilt_deg, box)
    doys = np.array([(t0 + dt.timedelta(days=d)).timetuple().tm_yday for d in range(nd)])
    years = np.array([(t0 + dt.timedelta(days=d)).year for d in range(nd)])
    return Result(t0, daily, depth, cens, flags, alarms, doys, years, air[:nd])


def season_forecast(r: Result, year: int, doy: int, station: Daily | None = None):
    sa = None
    if station is not None:
        sa = (station.mean, np.array([x.timetuple().tm_yday for x in station.dates]), np.array([x.year for x in station.dates]))
    return forecast.forecast(r.depth, r.censored, r.air, r.doys, r.years, year, doy, station_air=sa)
