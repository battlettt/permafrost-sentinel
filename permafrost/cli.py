"""permafrost: command line."""
from __future__ import annotations

import argparse
import json
import sys


def _fmt_depth(d, c):
    return "deeper than 2.0 m" if c else f"{d:.2f} m"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="permafrost", description="Thaw depth and tilt monitoring for northern runways")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sim", help="simulate one node at a real station and show what the server makes of it")
    s.add_argument("--station", choices=["inuvik", "iqaluit"], default="inuvik")
    s.add_argument("--year", type=int, default=2019)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--log", help="also write the node's packets here as a gateway log (JSON lines)")
    e = sub.add_parser("eval", help="run the benchmark and write reports/BENCHMARK.md")
    e.add_argument("--seed", type=int, default=101)
    e.add_argument("--sites", type=int, default=6)
    an = sub.add_parser("analyze", help="analyze a gateway packet log")
    an.add_argument("log")
    an.add_argument("--station", choices=["inuvik", "iqaluit"], help="nearest ECCC station for air temperature")
    an.add_argument("--station-csv", help="or a CSV made by `permafrost fetch`")
    an.add_argument("--node", type=int)
    an.add_argument("--offsets", help="ice-bath readings of the five probes, comma separated, subtracted from every reading")
    li = sub.add_parser("listen", help="log packets from the test gateway (firmware/receiver) on a USB port")
    li.add_argument("port")
    li.add_argument("--out", default="sentinel.jsonl")
    d = sub.add_parser("decode", help="decode one packet given as hex")
    d.add_argument("hex")
    f = sub.add_parser("fetch", help="download an ECCC station's daily record (needs internet)")
    f.add_argument("climate_id")
    f.add_argument("out")
    a = ap.parse_args(argv)

    if a.cmd == "decode":
        from .packet import decode
        p = decode(bytes.fromhex(a.hex))
        tx, ty = p.tilt
        print(json.dumps({"node": p.node, "seq": p.seq, "temps_c": p.temps_c, "tilt_deg": [round(tx, 4), round(ty, 4)],
                          "box_c": round(p.box_c, 2), "batt_mv": p.batt_mv, "batt_temp_c": p.batt_temp_c, "flags": p.flags}))
        return 0
    if a.cmd == "listen":
        from .ingest import listen
        listen(a.port, a.out)
        return 0
    if a.cmd == "fetch":
        from .data import fetch
        print(f"{fetch(a.climate_id, a.out)} days written to {a.out}")
        return 0
    if a.cmd == "eval":
        from .eval import main as ev
        r = ev(a.seed, a.sites)
        print(json.dumps(r, indent=1, default=float))
        return 0
    if a.cmd in ("sim", "analyze"):
        from . import data
        from .pipeline import air_for, analyze, season_forecast
        import numpy as np
        if a.cmd == "sim":
            from . import sim
            nodes = sim.simulate(a.station, years=range(a.year - 1, a.year + 1), n_sites=1, seed=a.seed)
            n = nodes[0]
            st = data.station(a.station)
            temps, tl, box, t0 = n.temps, n.tilt, n.box_t, n.t0
            if a.log:
                from .ingest import node_to_log
                with open(a.log, "w") as fh:
                    for line in node_to_log(n):
                        fh.write(line + "\n")
            print(f"{st.name}, simulated ground: water {n.site.theta:.2f}, n-factors {n.site.n_thaw:.2f} / {n.site.n_freeze:.2f}")
            print(f"injected faults: {[(f.kind, 'probe', f.probe) for f in n.faults] or 'none'}; ground movements: "
                  f"{[(e.kind, round(e.mag_deg, 2)) for e in n.events] or 'none'}")
        else:
            from .ingest import read_log
            ser = read_log(open(a.log), node=a.node)
            st = data.load_csv(a.station_csv, a.station_csv) if a.station_csv else data.station(a.station or "inuvik")
            temps, tl, box, t0 = ser.temps, ser.tilt, ser.box_t, ser.t0
            if a.offsets:
                off = np.array([float(x) for x in a.offsets.split(",")])
                if len(off) != 5:
                    ap.error("--offsets needs five numbers")
                bad = np.isin(temps, (-127.0, 85.0))
                temps = np.where(bad, temps, temps - off[None, :])
            print(f"node {ser.node}: {int(np.sum(~np.isnan(ser.temps[:, 0])))} packets, {ser.bad_crc} bad CRC, {ser.duplicates} duplicates")
        nd = temps.shape[0] // 24
        r = analyze(temps, tl, box, t0, air_for(st, t0, nd))
        for y in sorted(set(r.years.tolist())):
            m = r.years == y
            if not np.any(~np.isnan(r.depth[m])):
                continue
            i = int(np.nanargmax(np.where(m, r.depth, np.nan)))
            print(f"{y}: deepest thaw {_fmt_depth(r.depth[i], r.censored[i])} on {r.date(i)}")
            for doy, name in ((196, "15 Jul"), (227, "15 Aug")):
                if np.any(m & (r.doys == doy)):
                    f = season_forecast(r, y, doy, st)
                    if f:
                        print(f"   forecast on {name}: season maximum {f.alt:.2f} m (weather range {f.lo:.2f} to {f.hi:.2f})")
        for g in r.flags:
            print(f"probe {g.probe + 1} ({[0.25, 0.5, 1.0, 1.5, 2.0][g.probe]} m): {g.kind} from {r.date(g.hour // 24)}")
        for al in r.alarms:
            print(f"tilt alarm {r.date(al.day)}: post moving on axis {'XY'[al.axis]}, {al.change_deg:+.2f} degree so far")
        if a.cmd == "sim" and n.events:
            for e in n.events:
                print(f"(truth: {e.kind} of {e.mag_deg:.2f} degree from {n.date(e.start // 24)})")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
