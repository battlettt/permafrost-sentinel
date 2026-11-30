# Roadmap

## Done (v0.1)
* ECCC daily air temperatures for Inuvik and Iqaluit, and `permafrost fetch` for any other station.
* 1-D ground heat-conduction simulator with a power-law freezing curve, n-factor surface and geothermal flux.
* Simulated nodes: five probes, tilt with temperature drift, ground movements, probe faults, lost packets.
* Thaw-depth estimate from the thawed-zone gradient, with a "deeper than the string" answer.
* Season-maximum forecast with the Stefan equation and the station's earlier years.
* Temperature-compensated CUSUM for frost heave and thaw settlement.
* Probe fault checks: disconnected, power-on value, out of range, stuck, drift at freeze-back.
* 29-byte LoRa packet with CRC, node firmware (PowerFeather V2), test gateway firmware, `permafrost listen`.
* Benchmark against the deepest-probe and fixed-threshold baselines.

## Next
1. **Build one node and run it for a winter.** Log the canister temperature (the battery thermistor), packets
   received per day and battery voltage. The ground temperatures behind the buried-canister design come from the
   simulator; this checks them.
2. **Compare with a reference.** Put the node beside an existing borehole or a frost tube (GTN-P, the
   Government of the Northwest Territories or a university monitoring site) and compare thaw depth through one
   season. Mechanical probing at the end of August gives a second check.
3. **Catch drift on probes that never thaw.** The freeze-back test cannot see the 2.0 m probe. A probe at 2.0 m
   in permafrost changes very slowly and smoothly, so a model of its expected annual curve from the probes above
   could flag a steady departure.
4. **A radio rated to -40 C.** The RFM95W is rated to -20 C, which is why the electronics are buried. A module
   built on the same SX1276 chip but rated to -40 C would allow a simpler box on the post.
5. **Forecast intervals from more than weather.** The range is widened by the node's own past errors; with
   several nodes on one runway, their shared errors could be learned instead.
6. **Use the station's snow depth.** ECCC records snow on the ground; a winter n-factor from it would make the
   simulator and the forecaster better in years with thin or late snow.
