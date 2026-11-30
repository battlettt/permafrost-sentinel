"""Benchmark against naive baselines on simulated nodes driven by real ECCC air temperatures.

Writes reports/BENCHMARK.md. Detector settings were chosen on separate simulator seeds (3, 5, 8, 11,
Inuvik 2006 to 2013); the benchmark uses seed 101, which was never used for tuning.
"""
from __future__ import annotations

import pickle
import time
from pathlib import Path

import numpy as np

from . import data, faults, forecast, sim, thaw, tilt
from .pipeline import air_for

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
RUNS = {"inuvik": (2004, 2025), "iqaluit": (2008, 2022)}
FORECAST_DAYS = {"15 July": 196, "15 August": 227}


def nodes_for(station, seed, n_sites):
    CACHE.mkdir(exist_ok=True)
    y0, y1 = RUNS[station]
    f = CACHE / f"{station}_{y0}_{y1}_s{seed}_n{n_sites}.pkl"
    if f.exists():
        return pickle.load(open(f, "rb"))
    nodes = sim.simulate(station, years=range(y0, y1 + 1), n_sites=n_sites, seed=seed)
    pickle.dump(nodes, open(f, "wb"))
    return nodes


def _calendar(n):
    nd = n.days
    doy = np.array([n.date(i).timetuple().tm_yday for i in range(nd)])
    yr = np.array([n.date(i).year for i in range(nd)])
    return nd, doy, yr


def run(seed: int = 101, n_sites: int = 6):
    t_start = time.time()
    out = {"thaw": {}, "alt": {}, "fc": {}, "tilt": {}, "faults": {}}
    acc = {k: [] for k in ("naive_clean", "ours_clean", "naive_faulty", "ours_faulty")}
    alt = {k: [] for k in ("naive", "ours", "naive_clean", "ours_clean")}
    deep = {"seasons": 0, "flagged": 0}
    shallow_false_deep = 0
    fc = {name: {"stefan": [], "current": [], "naive": [], "covered": [], "covered_hist": []} for name in FORECAST_DAYS}
    tl = {m: {"det": 0, "events": 0, "delays": [], "false": 0} for m in ("cusum", "thr0.5", "thr0.25")}
    tl_mag = {"cusum": [], "thr0.5": [], "thr0.25": []}
    node_years = 0.0
    fl = {k: {"n": 0, "caught": 0, "delays": []} for k in sim.FAULT_KINDS}
    false_flags, probe_years = 0, 0.0
    spikes_total = spikes_removed = 0
    n_nodes = 0
    for station in RUNS:
        st = data.station(station)
        sa = (st.mean, np.array([x.timetuple().tm_yday for x in st.dates]), np.array([x.year for x in st.dates]))
        for n in nodes_for(station, seed, n_sites):
            n_nodes += 1
            nd, doy, yr = _calendar(n)
            air = air_for(st, n.t0, nd)
            truth = n.true_thaw[:nd * 24].reshape(nd, 24).mean(1)
            season = (doy >= 152) & (doy <= 273) & (truth > 0) & (truth <= 2.0)
            tm = thaw.season_max(truth, yr)
            res = {}
            for kind, temps in (("clean", n.temps_clean), ("faulty", n.temps)):
                valid, daily, flags = faults.check(temps, n.t0)
                est, cens = thaw.estimate(daily, air)
                nv = thaw.naive(thaw.raw_daily(temps))
                res[kind] = (est, cens, nv, flags, valid)
                m = season & ~np.isnan(est)
                acc[f"naive_{kind}"] += list(np.abs(nv - truth)[m])
                acc[f"ours_{kind}"] += list(np.abs(est - truth)[m])
            # season maximum on both streams; forecasts on the faulty one (the realistic one)
            ec_, cc_, nc_ = res["clean"][:3]
            emc = thaw.season_max(np.where(cc_, np.nan, ec_), yr)
            nmc = thaw.season_max(nc_, yr)
            est, cens, nv, flags, valid = res["faulty"]
            em = thaw.season_max(np.where(cens, np.nan, est), yr)
            nm = thaw.season_max(nv, yr)
            past_err = {name: [] for name in FORECAST_DAYS}
            for y in sorted(tm):
                if np.sum(yr == y) < 365:
                    continue
                if tm[y] > 2.0:
                    deep["seasons"] += 1
                    deep["flagged"] += int(np.any(cens[(yr == y)]))
                    continue
                shallow_false_deep += int(np.any(cens[(yr == y)]))
                alt["naive"].append(nm[y] - tm[y])
                alt["ours"].append(em[y] - tm[y])
                alt["naive_clean"].append(nmc[y] - tm[y])
                alt["ours_clean"].append(emc[y] - tm[y])
                for name, fd in FORECAST_DAYS.items():
                    f = forecast.forecast(est, cens, air, doy, yr, y, fd, station_air=sa)
                    if f is None:
                        continue
                    sel = (yr == y) & (doy <= fd)
                    margin = max(np.max(np.abs(past_err[name])), 0.05) if len(past_err[name]) >= 2 else 0.15
                    lo, hi = f.lo - margin, f.hi + margin
                    fc[name]["stefan"].append(f.alt - tm[y])
                    fc[name]["current"].append(f.current - tm[y])
                    fc[name]["naive"].append(float(np.max(nv[sel])) - tm[y])
                    fc[name]["covered"].append(lo <= tm[y] <= hi)
                    if len(past_err[name]) >= 2:
                        fc[name]["covered_hist"].append(lo <= tm[y] <= hi)
                    past_err[name].append(f.alt - tm[y])
            # faults
            probe_years += 5 * nd / 365
            for f_ in n.faults:
                fl[f_.kind]["n"] += 1
                end = f_.start + f_.hours
                hits = [g for g in flags if g.probe == f_.probe and f_.start <= g.hour <= end + 24 * 30
                        and (g.kind == f_.kind or (f_.kind == "drift" and g.kind == "drift"))]
                if hits:
                    fl[f_.kind]["caught"] += 1
                    fl[f_.kind]["delays"].append((hits[0].hour - f_.start) / 24)
            for g in flags:
                if g.kind == "power":
                    continue
                if not any(g.probe == f_.probe and f_.start <= g.hour <= f_.start + f_.hours + 24 * 30 for f_ in n.faults):
                    false_flags += 1
            sp = n.temps == sim.POWER_ON
            spikes_total += int(sp.sum())
            spikes_removed += int((sp & ~valid).sum())
            # tilt
            node_years += nd / 365
            for name, fn in (("cusum", lambda: tilt.detect(n.tilt, n.box_t)),
                             ("thr0.5", lambda: tilt.threshold_baseline(n.tilt, 0.5)),
                             ("thr0.25", lambda: tilt.threshold_baseline(n.tilt, 0.25))):
                a = fn()
                d_, dl, fa = tilt.score(a, n.events, nd)
                tl[name]["det"] += d_
                tl[name]["events"] += len(n.events)
                tl[name]["delays"] += dl
                tl[name]["false"] += fa
                for e in n.events:
                    s0, s1 = e.start // 24, (e.start + e.hours) // 24 + 30
                    tl_mag[name].append((e.mag_deg, any(s0 <= x.day <= s1 for x in a)))
    out["meta"] = {"seed": seed, "nodes": n_nodes, "node_years": node_years, "seconds": time.time() - t_start}
    out["thaw"] = {k: (float(np.mean(v)), float(np.percentile(v, 90)), len(v)) for k, v in acc.items()}
    out["alt"] = {k: (float(np.mean(np.abs(v))), float(np.mean(v)), len(v)) for k, v in alt.items()}
    out["deep"] = deep | {"shallow_flagged_deep": shallow_false_deep}
    out["fc"] = {name: {"stefan": float(np.mean(np.abs(d["stefan"]))), "stefan_bias": float(np.mean(d["stefan"])),
                        "current": float(np.mean(np.abs(d["current"]))), "naive": float(np.mean(np.abs(d["naive"]))),
                        "covered": float(np.mean(d["covered"])), "covered_hist": float(np.mean(d["covered_hist"])) if d["covered_hist"] else float("nan"),
                        "n": len(d["stefan"]), "n_hist": len(d["covered_hist"])} for name, d in fc.items()}
    out["tilt"] = {}
    for name, d in tl.items():
        mags = np.array(tl_mag[name])
        small = mags[mags[:, 0] < 0.3] if len(mags) else mags
        out["tilt"][name] = {"det": d["det"], "events": d["events"], "delay": float(np.median(d["delays"])) if d["delays"] else float("nan"),
                             "false_per_year": d["false"] / node_years, "small_det": float(small[:, 1].mean()) if len(small) else float("nan"),
                             "small_n": len(small)}
    out["faults"] = {k: {"n": v["n"], "caught": v["caught"], "delay": float(np.median(v["delays"])) if v["delays"] else float("nan")} for k, v in fl.items()}
    out["faults_false_per_probe_year"] = false_flags / probe_years
    out["spikes"] = (spikes_removed, spikes_total)
    return out


def write_report(r, path=ROOT / "reports" / "BENCHMARK.md"):
    m = r["meta"]
    th, al, fc, tl, fa = r["thaw"], r["alt"], r["fc"], r["tilt"], r["faults"]
    L = []
    L.append("# Permafrost Sentinel benchmark\n")
    L.append(f"{m['nodes']} simulated nodes, {m['node_years']:.0f} node-years. Each node is driven by real daily air temperatures "
             "from Environment and Climate Change Canada: Inuvik Climate (climate ID 2202578, 2004 to 2025) and Iqaluit Climate "
             "(2402592, 2008 to 2022). Six random ground types per station (water content, conductivity, n-factors, "
             "freezing curve). Everything below the air temperature is simulated: the ground (1-D heat conduction with "
             "freezing), the probes (calibration residual of 0.05 C, noise, 1/16 C steps), the post's tilt, faults "
             "and 2 % lost packets. Detector settings were picked on other simulator seeds (3, 5, 8, 11, "
             f"Inuvik 2006 to 2013); this run is seed {m['seed']}. Run with `permafrost eval`: about 8 minutes the first time, "
             "faster afterwards because the simulated nodes are cached in .cache/.\n")
    L.append("## Thaw depth, every day from June to September\n")
    L.append("Truth is the simulated 0 C isotherm. Days where the true thaw is past the 2.0 m probe are left out.\n")
    L.append("| Method | Probes healthy: mean error | 90th percentile | With injected faults: mean error | 90th percentile |")
    L.append("|---|---|---|---|---|")
    L.append(f"| Naive (depth of the deepest probe above 0 C) | {th['naive_clean'][0]*100:.1f} cm | {th['naive_clean'][1]*100:.1f} cm | {th['naive_faulty'][0]*100:.1f} cm | {th['naive_faulty'][1]*100:.1f} cm |")
    L.append(f"| Permafrost Sentinel (fault checks, thawed-zone gradient) | {th['ours_clean'][0]*100:.1f} cm | {th['ours_clean'][1]*100:.1f} cm | {th['ours_faulty'][0]*100:.1f} cm | {th['ours_faulty'][1]*100:.1f} cm |")
    L.append(f"\n{th['ours_clean'][2]} station-days.\n")
    L.append("## Season maximum (active-layer thickness)\n")
    L.append("| Method | Probes healthy: mean error | Bias | With injected faults: mean error | Bias |")
    L.append("|---|---|---|---|---|")
    L.append(f"| Naive | {al['naive_clean'][0]*100:.1f} cm | {al['naive_clean'][1]*100:+.1f} cm | {al['naive'][0]*100:.1f} cm | {al['naive'][1]*100:+.1f} cm |")
    L.append(f"| Permafrost Sentinel | {al['ours_clean'][0]*100:.1f} cm | {al['ours_clean'][1]*100:+.1f} cm | {al['ours'][0]*100:.1f} cm | {al['ours'][1]*100:+.1f} cm |")
    dp = r["deep"]
    L.append(f"\n{al['ours'][2]} node-seasons. With faults, one 85 C power-on reading a season is enough to make the naive maximum "
             "jump to the 2.0 m probe, which is most of its error in the right-hand column.")
    if dp["seasons"]:
        L.append(f"In {dp['seasons']} more seasons the thaw went past 2.0 m; Permafrost Sentinel reported \"deeper than the string\" "
                 f"in {dp['flagged']} of them.")
    else:
        L.append("No simulated season thawed past the 2.0 m probe, so the \"deeper than the string\" answer is not tested here.")
    L.append(f"Permafrost Sentinel wrongly reported \"deeper than the string\" at some point in {dp['shallow_flagged_deep']} of the "
             f"{al['ours'][2]} seasons (with faults injected).\n")
    L.append("## Forecasting the season maximum\n")
    L.append("Stefan equation fitted to the node's own thaw estimates so far, with the rest of the season's thawing "
             "degree-days taken from the same station's earlier years only. Naive: the deepest probe above 0 C so far.\n")
    L.append("| Forecast made on | Naive | Deepest estimate so far | Stefan forecast | Stefan bias | Range contains the truth |")
    L.append("|---|---|---|---|---|---|")
    for name, d in fc.items():
        L.append(f"| {name} ({d['n']} seasons) | {d['naive']*100:.1f} cm | {d['current']*100:.1f} cm | {d['stefan']*100:.1f} cm | {d['stefan_bias']*100:+.1f} cm | {d['covered']*100:.0f} % (after 2 seasons of history: {d['covered_hist']*100:.0f} % of {d['n_hist']}) |")
    L.append("\nThe range is the 10th to 90th percentile of earlier years' remaining thaw, widened by the largest error this node's "
             "own forecasts made in earlier seasons (15 cm before it has two seasons). Weather alone made a range that was far too narrow.\n")
    L.append("## Frost heave and thaw settlement (tilt)\n")
    L.append("Half of the node-years carry one ground movement of 0.1 to 1.0 degree over 7 to 45 days, heave in autumn or "
             "settlement in late summer. The sensor's zero point moves with temperature by up to 0.005 degree per C "
             "(about 0.09 mg per C, inside the datasheet's +-15 mg over its range), and the box swings with the weather and the sun. "
             "An alarm counts if it comes between the start of a movement and 30 days after it ends.\n")
    L.append("| Method | Movements caught | Of those under 0.3 degree | Median delay | False alarms per node-year |")
    L.append("|---|---|---|---|---|")
    for name, label in (("thr0.5", "Fixed threshold, 0.5 degree"), ("thr0.25", "Fixed threshold, 0.25 degree"), ("cusum", "Permafrost Sentinel (temperature-compensated CUSUM)")):
        d = tl[name]
        L.append(f"| {label} | {d['det']} of {d['events']} ({d['det']/d['events']*100:.0f} %) | {d['small_det']*100:.0f} % of {d['small_n']} | {d['delay']:.0f} days | {d['false_per_year']:.2f} |")
    L.append("\n## Probe faults\n")
    L.append("About a third of node-years get one fault on a random probe.\n")
    L.append("| Fault | Injected | Flagged | Median time to flag |")
    L.append("|---|---|---|---|")
    names = {"disconnect": "Disconnected (-127 C), 3 to 30 days", "stuck": "Stuck at one value, 10 to 60 days", "drift": "Drifting 1 to 4 C per year"}
    for k, d in fa.items():
        L.append(f"| {names[k]} | {d['n']} | {d['caught']} ({d['caught']/max(d['n'],1)*100:.0f} %) | {d['delay']:.1f} days |")
    sr, stt = r["spikes"]
    L.append(f"\nPower-on 85 C readings (0.2 % of readings): {sr} of {stt} removed. False fault flags on healthy probes: "
             f"{r['faults_false_per_probe_year']:.3f} per probe-year.\n")
    L.append("Drift is only caught at the next autumn freeze-back, when the probe's zero-curtain plateau can be compared with its "
             "earlier ones, so it takes months. A probe that never thaws (usually the 2.0 m one) never shows that plateau, and "
             "drift on it is not caught at all. Drifts that start late in the record have no freeze-back left to show up in.\n")
    L.append("## What this does not show\n")
    L.append("* The ground model is the standard n-factor plus 1-D conduction model. Real ground has rain, changing snow, "
             "groundwater and ice that melts out; real errors will be larger.")
    L.append("* Simulated probes, tilt and faults follow rules written for this project, and the detectors were written knowing them. "
             "They were tuned on separate seeds, but a field season is the real test (see docs/ROADMAP.md).")
    L.append("* Thaw settlement is detected only as tilt of the post. The heat model does not settle the ground.")
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(L) + "\n")
    return path


def main(seed: int = 101, n_sites: int = 6):
    r = run(seed, n_sites)
    write_report(r)
    return r
