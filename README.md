# Permafrost Sentinel

Watches the ground under a northern runway or building for thaw and movement, with one solar node that sleeps
almost all the time.

A string of five temperature probes sits in a hole at 0.25, 0.5, 1.0, 1.5 and 2.0 m. An inclinometer on a post
beside it measures tilt. Once an hour an ESP32-S3 wakes up, reads them, sends one 29-byte LoRa packet and goes
back to sleep. The server works out how deep the ground has thawed today, forecasts how deep it will thaw by the
end of the season, catches frost heave and thaw settlement in the tilt, and flags probes that have failed.

## Why it is better than reading the deepest warm probe

The usual reading is "the ground has thawed down to the deepest probe above 0 C". In a simulated benchmark of
222 node-years driven by real Environment and Climate Change Canada air temperatures for Inuvik and Iqaluit
([reports/BENCHMARK.md](reports/BENCHMARK.md)):

| | Naive or fixed threshold | Permafrost Sentinel |
|---|---|---|
| Daily thaw depth, mean error (healthy probes) | 23.1 cm | 3.2 cm |
| Daily thaw depth, mean error (with probe faults) | 29.8 cm | 8.9 cm |
| Season maximum thaw, mean error (with probe faults) | 81.7 cm | 8.8 cm |
| Season maximum forecast on 15 July, mean error | 68.8 cm | 13.3 cm, range holds the truth 92 % of the time |
| Ground movements caught (0.1 to 1.0 degree) | 75 of 110 at 0.5 degree, 101 of 110 at 0.25 degree | 110 of 110, median 4 days |
| False tilt alarms per node-year | 0.07 and 0.37 | 0.00 |

Four things do that:

1. **The thawed-zone gradient.** Above the thaw front the temperature falls roughly linearly to 0 C, so the
   slope through the thawed probes points to the front between probes, instead of snapping to a probe depth.
2. **Fault checks before anything else.** A disconnected probe (-127 C), a power-on reading (85 C), a stuck
   value or a drifting probe is removed first. One 85 C reading a season is enough to send the naive maximum to
   2.0 m.
3. **The Stefan equation for the forecast.** Thaw depth grows with the square root of the thawing degree-days.
   The node fits that to its own estimates so far and takes the rest of the season's warmth from the station's
   earlier years only.
4. **Temperature-compensated CUSUM for tilt.** The inclinometer's zero point moves with temperature, and the box
   swings with the weather. The node learns that coefficient from within-day changes, removes it, and runs a
   two-sided CUSUM on the daily change in tilt.

Probe drift is the weak spot: only 9 of 25 drifting probes were caught, after a median of 235 days, because the
check needs an autumn freeze-back to compare against. The [roadmap](docs/ROADMAP.md) has the fix.

## What is real and what is simulated

* **Real:** the daily air temperatures (ECCC climate stations 2202578 and 2402592, in `data/`), and every part,
  pin and protocol detail in the hardware docs, checked against the maker's datasheets.
* **Simulated:** everything under the air. A 1-D heat-conduction model with freezing turns the air temperature
  into ground temperatures for six random ground types per station; the probes, tilt, ground movements, faults
  and lost packets are simulated on top. The detectors were tuned on different simulator seeds from the
  benchmark, but no node has been built or put in the ground yet.
* **Not compiled here:** the firmware in `firmware/` is compiled by GitHub Actions (arduino-cli, ESP32 core),
  not on this machine. Its packet encoder and SCA3300 frame builder are tested against the Python decoder by a
  host C test (`firmware/test/packet_test.c`).

## Run it

```bash
pip install -e ".[dev]"
permafrost sim --station inuvik --year 2019 --log node.jsonl   # one simulated node, as gateway log lines
permafrost analyze node.jsonl --station inuvik                 # thaw, forecast, tilt alarms, faults
permafrost eval                                                # the benchmark (about 8 minutes the first time)
pytest -q
```

With a gateway (any ESP32-S3 board and an RFM95W running `firmware/receiver`) on USB:

```bash
pip install -e ".[gateway]"
permafrost listen /dev/ttyACM0 --out runway.jsonl
permafrost decode <packet hex>
permafrost fetch 2202578 data/other_station.csv                # any other ECCC station
```

## Hardware

About C$360 per node: an ESP32-S3 PowerFeather V2 with a LiFePO4 cell and a battery thermistor (so it never
charges below 0 C), an RFM95W radio, a Murata SCA3300 inclinometer, five DS18B20 probes and a small solar panel.
The radio is only rated to -20 C, so the electronics live in a buried canister with its bottom at 1.0 m and the
antenna on the post. One reading an hour uses about 480 mAh a year, so a 6000 mAh cell rides through the polar
night. See [docs/HARDWARE.md](docs/HARDWARE.md). A picture-by-picture assembly manual is in the Hardware Build
Book.

## Rules this project keeps

* **Get written permission before drilling anywhere near a runway or a building's foundation, and call or click
  before you dig.** A runway edge has lights, cables and drainage you cannot see, and the airport operator decides
  where anything may go.
* This is a monitoring aid, not a substitute for a geotechnical engineer. Do not make a decision about a runway or
  a building from it alone.
