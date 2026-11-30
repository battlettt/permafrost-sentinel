"""Environment and Climate Change Canada daily climate data.

The two stations shipped in data/ were downloaded from the ECCC GeoMet API
(api.weather.gc.ca, collection climate-daily) under the Open Government Licence - Canada.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parent.parent / "data"

STATIONS = {
    "inuvik": ("INUVIK CLIMATE", "2202578", DATA / "inuvik_climate_2202578.csv"),
    "iqaluit": ("IQALUIT CLIMATE", "2402592", DATA / "iqaluit_climate_2402592.csv"),
}


@dataclass
class Daily:
    name: str
    dates: list            # datetime.date, consecutive
    mean: np.ndarray       # daily mean air temperature, C (gaps filled)
    tmin: np.ndarray
    tmax: np.ndarray
    filled: np.ndarray     # True where the value was missing and interpolated

    def year_ok(self, year: int, max_missing: int = 30) -> bool:
        idx = [i for i, d in enumerate(self.dates) if d.year == year]
        return len(idx) >= 365 and int(self.filled[idx].sum()) <= max_missing

    def years(self, max_missing: int = 30):
        return sorted({d.year for d in self.dates if self.year_ok(d.year, max_missing)})


def _f(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return np.nan


def load_csv(path, name="") -> Daily:
    rows = list(csv.DictReader(open(path)))
    d0 = dt.date.fromisoformat(rows[0]["date"])
    d1 = dt.date.fromisoformat(rows[-1]["date"])
    n = (d1 - d0).days + 1
    mean, lo, hi = (np.full(n, np.nan) for _ in range(3))
    for r in rows:
        i = (dt.date.fromisoformat(r["date"]) - d0).days
        mean[i], lo[i], hi[i] = _f(r["mean_c"]), _f(r["min_c"]), _f(r["max_c"])
    # a missing mean with a min and max present is their average, as ECCC defines it
    m = np.isnan(mean) & ~np.isnan(lo) & ~np.isnan(hi)
    mean[m] = (lo[m] + hi[m]) / 2
    filled = np.isnan(mean)
    good = np.flatnonzero(~filled)
    first, last = good[0], good[-1]
    sl = slice(first, last + 1)
    mean, lo, hi, filled = mean[sl], lo[sl], hi[sl], filled[sl]
    x = np.arange(len(mean))
    ok = ~np.isnan(mean)
    mean = np.interp(x, x[ok], mean[ok])
    rng = hi - lo
    okr = ~np.isnan(rng)
    rng = np.interp(x, x[okr], rng[okr]) if okr.any() else np.full(len(x), 8.0)
    lo, hi = mean - rng / 2, mean + rng / 2
    dates = [d0 + dt.timedelta(days=int(first + i)) for i in range(len(mean))]
    return Daily(name, dates, mean, lo, hi, filled)


def station(key: str) -> Daily:
    name, _, path = STATIONS[key]
    return load_csv(path, name)


def hourly(d: Daily) -> np.ndarray:
    """Hourly air temperature from daily mean and range: a cosine peaking at 15:00 local."""
    h = np.arange(24)
    shape = np.cos(2 * np.pi * (h - 15) / 24)
    amp = (d.tmax - d.tmin) / 2
    return (d.mean[:, None] + amp[:, None] * shape[None, :]).ravel()


def fetch(climate_id: str, out: str) -> int:
    """Download a station's whole daily record from the ECCC GeoMet API to a CSV like the ones in data/."""
    rows, off = [], 0
    while True:
        url = ("https://api.weather.gc.ca/collections/climate-daily/items?f=json"
               f"&CLIMATE_IDENTIFIER={climate_id}&limit=10000&offset={off}&sortby=LOCAL_DATE"
               "&properties=LOCAL_DATE,MEAN_TEMPERATURE,MIN_TEMPERATURE,MAX_TEMPERATURE,SNOW_ON_GROUND")
        with urllib.request.urlopen(url, timeout=120) as r:
            feats = json.load(r)["features"]
        rows += [f["properties"] for f in feats]
        if len(feats) < 10000:
            break
        off += 10000
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "mean_c", "min_c", "max_c", "snow_cm"])
        for p in rows:
            w.writerow([p["LOCAL_DATE"][:10], p["MEAN_TEMPERATURE"], p["MIN_TEMPERATURE"], p["MAX_TEMPERATURE"], p["SNOW_ON_GROUND"]])
    return len(rows)
