# Permafrost Sentinel benchmark

12 simulated nodes, 222 node-years. Each node is driven by real daily air temperatures from Environment and Climate Change Canada: Inuvik Climate (climate ID 2202578, 2004 to 2025) and Iqaluit Climate (2402592, 2008 to 2022). Six random ground types per station (water content, conductivity, n-factors, freezing curve). Everything below the air temperature is simulated: the ground (1-D heat conduction with freezing), the probes (calibration residual of 0.05 C, noise, 1/16 C steps), the post's tilt, faults and 2 % lost packets. Detector settings were picked on other simulator seeds (3, 5, 8, 11, Inuvik 2006 to 2013); this run is seed 101. Run with `permafrost eval`: about 8 minutes the first time, faster afterwards because the simulated nodes are cached in .cache/.

## Thaw depth, every day from June to September

Truth is the simulated 0 C isotherm. Days where the true thaw is past the 2.0 m probe are left out.

| Method | Probes healthy: mean error | 90th percentile | With injected faults: mean error | 90th percentile |
|---|---|---|---|---|
| Naive (depth of the deepest probe above 0 C) | 23.1 cm | 42.1 cm | 29.8 cm | 49.6 cm |
| Permafrost Sentinel (fault checks, thawed-zone gradient) | 3.2 cm | 7.7 cm | 8.9 cm | 19.5 cm |

27043 station-days.

## Season maximum (active-layer thickness)

| Method | Probes healthy: mean error | Bias | With injected faults: mean error | Bias |
|---|---|---|---|---|
| Naive | 31.9 cm | -31.8 cm | 81.7 cm | +81.7 cm |
| Permafrost Sentinel | 6.0 cm | +5.9 cm | 8.8 cm | +6.0 cm |

222 node-seasons. With faults, one 85 C power-on reading a season is enough to make the naive maximum jump to the 2.0 m probe, which is most of its error in the right-hand column.
No simulated season thawed past the 2.0 m probe, so the "deeper than the string" answer is not tested here.
Permafrost Sentinel wrongly reported "deeper than the string" at some point in 8 of the 222 seasons (with faults injected).

## Forecasting the season maximum

Stefan equation fitted to the node's own thaw estimates so far, with the rest of the season's thawing degree-days taken from the same station's earlier years only. Naive: the deepest probe above 0 C so far.

| Forecast made on | Naive | Deepest estimate so far | Stefan forecast | Stefan bias | Range contains the truth |
|---|---|---|---|---|---|
| 15 July (202 seasons) | 68.8 cm | 34.2 cm | 13.3 cm | +6.6 cm | 92 % (after 2 seasons of history: 91 % of 178) |
| 15 August (202 seasons) | 78.2 cm | 11.4 cm | 9.6 cm | +5.9 cm | 93 % (after 2 seasons of history: 92 % of 178) |

The range is the 10th to 90th percentile of earlier years' remaining thaw, widened by the largest error this node's own forecasts made in earlier seasons (15 cm before it has two seasons). Weather alone made a range that was far too narrow.

## Frost heave and thaw settlement (tilt)

Half of the node-years carry one ground movement of 0.1 to 1.0 degree over 7 to 45 days, heave in autumn or settlement in late summer. The sensor's zero point moves with temperature by up to 0.005 degree per C (about 0.09 mg per C, inside the datasheet's +-15 mg over its range), and the box swings with the weather and the sun. An alarm counts if it comes between the start of a movement and 30 days after it ends.

| Method | Movements caught | Of those under 0.3 degree | Median delay | False alarms per node-year |
|---|---|---|---|---|
| Fixed threshold, 0.5 degree | 75 of 110 (68 %) | 6 % of 18 | 15 days | 0.07 |
| Fixed threshold, 0.25 degree | 101 of 110 (92 %) | 50 % of 18 | 10 days | 0.37 |
| Permafrost Sentinel (temperature-compensated CUSUM) | 110 of 110 (100 %) | 100 % of 18 | 4 days | 0.00 |

## Probe faults

About a third of node-years get one fault on a random probe.

| Fault | Injected | Flagged | Median time to flag |
|---|---|---|---|
| Disconnected (-127 C), 3 to 30 days | 33 | 33 (100 %) | 0.1 days |
| Stuck at one value, 10 to 60 days | 24 | 24 (100 %) | 7.1 days |
| Drifting 1 to 4 C per year | 25 | 9 (36 %) | 234.8 days |

Power-on 85 C readings (0.2 % of readings): 18721 of 18721 removed. False fault flags on healthy probes: 0.000 per probe-year.

Drift is only caught at the next autumn freeze-back, when the probe's zero-curtain plateau can be compared with its earlier ones, so it takes months. A probe that never thaws (usually the 2.0 m one) never shows that plateau, and drift on it is not caught at all. Drifts that start late in the record have no freeze-back left to show up in.

## What this does not show

* The ground model is the standard n-factor plus 1-D conduction model. Real ground has rain, changing snow, groundwater and ice that melts out; real errors will be larger.
* Simulated probes, tilt and faults follow rules written for this project, and the detectors were written knowing them. They were tuned on separate seeds, but a field season is the real test (see docs/ROADMAP.md).
* Thaw settlement is detected only as tilt of the post. The heat model does not settle the ground.
