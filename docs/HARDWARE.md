# Permafrost Sentinel hardware (one node)

The node sits beside a runway or a building's foundation: a probe string in a drilled hole, a post with a
solar panel, an antenna and a small inclinometer box, and a buried canister that holds the electronics and
the battery. Everything here was checked against the maker's documentation; the sources are listed at the end.

## Why the electronics go underground

The RFM95W radio module is rated for -20 to +70 C (HopeRF RFM95/96/97/98(W) datasheet, operating range), and
LiFePO4 cells are usually rated to discharge down to about -20 C. The air is colder than that for a large part of
the year at both stations in the benchmark (ECCC daily data, years with under 30 missing days):

| Station | Days per year with a low below -20 C | Coldest daily low |
|---|---|---|
| Inuvik Climate (2202578), 22 years | 117 | -43.2 C |
| Iqaluit Climate (2402592), 17 years | 112 | -43.1 C |

The ground is milder. In the benchmark's 12 simulated sites (6 ground types per station, the same real air
temperatures), the coldest the ground got was:

| Depth | Inuvik, worst site | Iqaluit, worst site | Hours below -20 C, worst site |
|---|---|---|---|
| 0.25 m | -27.9 C | -29.3 C | 12 % |
| 1.0 m | -21.0 C | -22.1 C | 1.1 % |
| 1.5 m | -18.1 C | -19.5 C | 0 |

So the canister's bottom sits at 1.0 m: below 1.0 m the battery would sit in permafrost and never warm above
0 C, which it must do to charge. Even at 1.0 m it may never charge at a site with a thin active layer, which
is why the battery is sized to run more than a year on its own (power budget below). These ground numbers come
from the simulator, not from a measurement; the first field season should log the canister temperature (the
battery thermistor does this) before anyone relies on them.

## Parts

| # | Part | Why this one | Approx. C$ |
|---|---|---|---|
| 1 | ESP32-S3 PowerFeather V2 | ESP32-S3-WROOM-1 with a TI BQ25628E charger that supports LiFePO4 (charge voltage settable 3.5 to 4.8 V), a MAX17260 fuel gauge, a switchable 3V3 output for the sensors, a 5 to 18 V solar input with a hold-the-panel-voltage setting, and about 20 uA in deep sleep | 50 |
| 2 | Semitec 103AT NTC thermistor (sold with the PowerFeather as an option) | goes on the battery; the charger then stops charging below 0 C (JEITA), so the cell is never charged frozen | 2 |
| 3 | One LiFePO4 cell, 3.2 V, about 6000 mAh (32700 size), with its own protection board and a JST-PH 2-pin lead | 3.2 V nominal, 3.6 V full; the PowerFeather SDK has a `Generic_LFP` battery type | 25 |
| 4 | 6 V solar panel, 3 to 6 W, open-circuit voltage under 18 V | the PowerFeather's input limit is 18 V; panel voltage rises in the cold, and a 6 V panel stays far below the limit | 25 |
| 5 | Adafruit RFM95W LoRa breakout, 900 MHz (product 3072) | SX1276 radio; the breakout has a 3.3 V regulator and level shifting, and the same part as City Watch | 28 |
| 6 | 915 MHz antenna, SMA, plus a uFL to SMA pigtail and 2 m of RG-58 or LMR-200 with SMA ends | the antenna goes on top of the post; the radio stays in the canister | 35 |
| 7 | Murata SCA3300-D01-PCB chip carrier | the SCA3300 accelerometer used as an inclinometer: 3.0 to 3.6 V, SPI mode 0, rated -40 to +125 C, so it can live in the cold box on the post. The carrier has its capacitors fitted and two 0.1 in headers (J1 8-pin, J2 7-pin) | 60 |
| 8 | Five DS18B20 waterproof probes (stainless tip, 3-wire cable) | -55 to +125 C, +-0.5 C from -10 to +85 C, 12-bit steps of 1/16 C; external power, not parasite | 25 |
| 9 | 4.7 kOhm resistor | the 1-Wire pull-up; fine for this short string (about 3 m of cable). A string tens of metres long would need a smaller value | 0.10 |
| 10 | 25 mm PVC pipe, 2.2 m, end caps, dry sand, 2-part epoxy | holds the five probes at fixed depths | 25 |
| 11 | 110 mm PVC drain pipe, 1.2 m, a solvent-welded bottom cap, a top cap with three cable glands, and silica gel | the canister | 40 |
| 12 | Small IP67 box, 2 m of outdoor (gel-filled or PE-jacket) Cat5e, steel post or pipe about 1.5 m, U-bolts | the inclinometer box, its cable and the post. The SCA3300 needs six conductors (3V3, GND, SCK, MISO, MOSI, CSB); Cat5e's twisted pairs let each fast signal run beside a ground | 45 |

About C$360 per node, before the drill or auger for the holes.

## Wiring

The PowerFeather's switched **3V3** pin powers everything external, so the firmware turns every sensor and the
radio completely off between readings (`Board.enable3V3(false)`).

| From | To (PowerFeather V2 label, ESP32-S3 GPIO) |
|---|---|
| RFM95W VIN | 3V3 |
| RFM95W GND | GND |
| RFM95W SCK, MISO, MOSI | SCK (GPIO39), MI (GPIO41), MO (GPIO40) |
| RFM95W CS | D5 (GPIO15) |
| RFM95W RST | D6 (GPIO16) |
| RFM95W G0 (DIO0) | D9 (GPIO17) |
| RFM95W G1 (DIO1) | D10 (GPIO18) |
| SCA3300 carrier J2-2 AVDD and J1-5 DVDD | 3V3 |
| SCA3300 carrier J1-1, J1-6, J1-7, J2-1 (grounds) | GND |
| SCA3300 carrier J2-3 CSB | D13 (GPIO11) |
| SCA3300 carrier J2-6 SCK, J2-5 MOSI, J2-4 MISO | the same SCK, MO, MI as the radio |
| DS18B20 red (VDD), black (GND) | 3V3, GND |
| DS18B20 data (yellow) | A0 (GPIO10), with the 4.7 kOhm resistor from A0 to 3V3 |
| 103AT thermistor | the PowerFeather's thermistor hole and GND, taped to the cell |
| Solar panel + / - | VDC / GND |
| Battery | the PowerFeather's JST-PH battery socket |

The SCA3300 carrier's XRESET, INT and CLK pins (J1-2, J1-3, J1-4) are for the SCL inclinometer versions and
stay unconnected. The inclinometer sits on about 1.5 m of Cat5e (SCK twisted with GND), so the firmware runs its SPI at 0.5 MHz
(the datasheet allows 0.1 to 8 MHz), and every SCA3300 frame carries a CRC that the firmware checks. GPIO45
and GPIO46 are ESP32-S3 strapping pins and GPIO5 and GPIO21 are used by the PowerFeather itself, so none of
them is used here.

```
post:   [solar panel]  [915 MHz antenna]  [IP67 box: SCA3300]
            |                 | coax              | Cat5e
ground ====|=================|===================|=====================
canister:  VDC          RFM95W (uFL)      SPI + CS + 3V3 + GND
(bottom    PowerFeather V2, LiFePO4 cell + 103AT, silica gel
 at 1.0 m)                     |
probe hole (2.2 m):  0.25  0.50  1.0  1.5  2.0 m  DS18B20 on one 3-wire cable
```

## Power budget

| State | Current | Time per hour | Charge per hour | Source |
|---|---|---|---|---|
| Deep sleep, 3V3 off | 24 uA | 3598.6 s | 86 mAs | PowerFeather docs, fuel gauge on |
| ESP32-S3 awake | 60 mA | 1.4 s | 84 mAs | estimate: measure it with the build |
| Five DS18B20 converting | 5 x 1.5 mA | 0.75 s | 5.6 mAs | DS18B20 datasheet, maximum |
| SCA3300 | 1.2 mA | 0.3 s | 0.4 mAs | SCA3300 datasheet |
| RFM95W transmit, 29 bytes at SF9 | 87 mA | 0.226 s | 19.7 mAs | 87 mA is the datasheet's +17 dBm figure, an upper bound for the +14 dBm used; time on air from the Semtech formula (`permafrost.packet.airtime_s`) |

About 196 mAs an hour, or 1.3 mAh a day and about 480 mAh a year at the battery (more after the
buck-boost converter's losses). A 6000 mAh cell holds roughly ten years of that, so the length of the polar
night does not matter. What matters is that the cell can deliver it at -20 C and that it is not charged below
0 C; the charger and the firmware both refuse to. Solar only tops it up in summers when the canister thaws.

## LoRa settings

915 MHz, 125 kHz bandwidth, spreading factor 9, coding rate 4/5, +14 dBm, one 29-byte packet an hour: 0.23 s on
air, a duty cycle of 0.006 %. 902 to 928 MHz is licence-exempt in Canada for low-power devices like this one.
Never power the radio without its antenna connected.

## Install

* **Get written permission before drilling anywhere near a runway or a building's foundation, and call or click
  before you dig (your province or territory's one-call service) to find buried services.** A runway edge has lights,
  cables and drainage you cannot see, and the airport operator decides where anything may go.
* Drill or auger the probe hole to 2.2 m and the canister hole to 1.2 m, about 1 m apart. Backfill both with
  the original material, tamped in layers, so the ground's thermal properties are disturbed as little as possible.
* The post goes into its own hole beside them, so its tilt follows the ground at the edge of the runway.

## Sources checked

* Murata SCA3300-D01 datasheet, Doc. No. 3165 Rev. 3: supply, current, SPI mode 0, 0.1 to 8 MHz, frame commands
  (Table 15), start-up sequence (Table 11), mode 4 = 5400 counts per g with a 10 Hz filter, temperature formula,
  WHOAMI = 0x51.
* Murata SCA3300/SCL3300/SCL3400/SCA3400 PCB Specification, Doc. No. 5814 Rev. 3: carrier pinout and capacitors.
* Maxim DS18B20 datasheet: 3.0 to 5.5 V, 750 ms at 12 bits, 1.5 mA active, 1 uA standby, power-on value 85 C,
  about 5 kOhm pull-up, parasite power not recommended above 100 C.
* HopeRF RFM95/96/97/98(W) datasheet: -20 to +70 C operating range, transmit currents, 0.2 uA sleep.
  Adafruit product page 3072: 3.3 V regulator and level shifting on the breakout.
* PowerFeather documentation (docs.powerfeather.dev) and SDK 2.x API: LiFePO4 support, `Generic_LFP`, JEITA
  cutoff at 0 C and 50 C with the 103AT, 5 to 18 V input, 3V3 switching, deep-sleep current, pin map.
  TI BQ25628E product page: 3.5 to 4.8 V charge voltage, -40 to 85 C operating range.
