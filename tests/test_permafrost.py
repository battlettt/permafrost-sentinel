import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from permafrost import data, faults, forecast, ground, ingest, packet, sim, thaw, tilt
from permafrost.cli import main as cli

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def node():
    """One simulated node, Inuvik 2017 to 2019, with faults and movements (about 10 s)."""
    return sim.simulate("inuvik", years=range(2017, 2020), n_sites=1, seed=4, spinup_years=2)[0]


# ------------------------------------------------------------------ data --
def test_eccc_files_load_and_gaps_are_filled():
    for key in data.STATIONS:
        d = data.station(key)
        assert len(d.dates) > 6000
        assert not np.isnan(d.mean).any()
        assert (np.diff([x.toordinal() for x in d.dates]) == 1).all()
    assert 2019 in data.station("inuvik").years()


def test_inuvik_climate_is_arctic():
    d = data.station("inuvik")
    jan = [m for m, x in zip(d.mean, d.dates) if x.month == 1]
    jul = [m for m, x in zip(d.mean, d.dates) if x.month == 7]
    assert np.mean(jan) < -20 and np.mean(jul) > 10


def test_hourly_keeps_daily_mean():
    d = data.station("iqaluit")
    h = data.hourly(d).reshape(-1, 24)
    assert np.allclose(h.mean(1), d.mean)


# ---------------------------------------------------------------- ground --
def test_steady_conduction_without_phase_change():
    s = ground.Site(theta=0.0, k_thaw=1.0, k_frozen=1.0, c_thaw=2e6, c_frozen=2e6, n_thaw=1, n_freeze=1, q_geo=0.0, t_init=5.0)
    m = ground.Model([s])
    for _ in range(24 * 30):
        m.step(5.0)
    assert np.allclose(m.T, 5.0, atol=1e-6)


def test_geothermal_flux_sets_bottom_gradient():
    s = ground.Site(theta=0.0, k_thaw=2.0, k_frozen=2.0, q_geo=0.06, t_init=-5.0)
    m = ground.Model([s])
    m.T = -5.0 + 0.03 * np.tile(ground.Z, 1)            # start from the steady answer: it must stay there
    for _ in range(24 * 60):
        m.step(-5.0)
    T = m.profiles()[0]
    grad = (T[-1] - T[-5]) / (ground.Z[-1] - ground.Z[-5])
    assert grad == pytest.approx(0.03, rel=0.15)        # q / k


def test_latent_heat_slows_thaw():
    dry = ground.Site(theta=0.05, t_init=-2.0)
    wet = ground.Site(theta=0.45, t_init=-2.0)
    air = np.full(24 * 60, 10.0)
    _, thaw_, _ = ground.run(air, [dry, wet])
    assert thaw_[0, -1] > thaw_[1, -1] * 1.5


def test_thaw_depth_interpolates_zero_crossing():
    z = np.array([0.0, 1.0, 2.0])
    assert ground.thaw_depth(np.array([4.0, 1.0, -1.0]), z) == pytest.approx(1.5)
    assert ground.thaw_depth(np.array([-1.0, -2.0, -3.0]), z) == 0.0


# ---------------------------------------------------------------- packet --
def test_sca3300_frames_match_datasheet_table_15():
    assert packet.sca_frame(0x04) == 0x040000F7          # read ACC_X
    assert packet.sca_frame(0x18) == 0x180000E5          # read STATUS
    assert packet.sca_frame(0x40) == 0x40000091          # read WHOAMI
    assert packet.sca_frame(0xB4, 3) == 0xB4000338       # mode 4
    assert packet.sca_frame(0xB4, 0x20) == 0xB4002098    # SW reset
    assert packet.sca_frame(0xB4, 4) == 0xB400046B       # power down


def test_sca3300_temperature_formula():
    assert packet.sca_temperature(5662) == pytest.approx(-273 + 5662 / 18.9)   # datasheet example, about 26.6 C


def test_crc16_check_value():
    assert packet.crc16(b"123456789") == 0x29B1


def test_packet_roundtrip_and_sentinels():
    p = packet.Packet(7, 65000, (113, -3, -2032, 1360, packet.NO_PROBE), packet.acc_from_tilt(1.25, -0.4), 5662, 3312, -12, 5)
    b = p.encode()
    assert len(b) == packet.SIZE == 29
    q = packet.decode(b)
    assert q.temps_c == [113 / 16, -3 / 16, -127.0, 85.0, None]
    assert q.tilt[0] == pytest.approx(1.25, abs=0.005) and q.tilt[1] == pytest.approx(-0.4, abs=0.005)
    assert q.batt_temp_c == -12 and q.flags == 5


def test_packet_rejects_corruption():
    b = bytearray(packet.Packet(1, 1, (0,) * 5, (0, 0, 5400), 0, 3300).encode())
    b[6] ^= 0x01
    with pytest.raises(packet.PacketError):
        packet.decode(bytes(b))
    with pytest.raises(packet.PacketError):
        packet.decode(bytes(b[:-1]))


def test_lora_airtime_sf9():
    # Semtech formula: 29 bytes, SF9, 125 kHz, CR 4/5, 8-symbol preamble, explicit header, CRC: 55 symbols
    assert packet.airtime_s(29, sf=9) == pytest.approx(0.2263, abs=1e-4)
    assert packet.airtime_s(29, sf=12) > 1.0


@pytest.mark.skipif(shutil.which("cc") is None, reason="no C compiler")
def test_firmware_encoder_matches_python(tmp_path):
    exe = tmp_path / "packet_test"
    subprocess.run(["cc", "-Wall", "-Werror", "-o", str(exe), str(ROOT / "firmware/test/packet_test.c")], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split()
    p = packet.Packet(7, 65000, (113, -3, -2032, 1360, packet.NO_PROBE), (1234, -567, 5399), 5662, 3312, -12, 5)
    assert out[0] == p.encode().hex()
    assert out[1:] == [f"{packet.sca_frame(0x04):08x}", f"{packet.sca_frame(0xB4, 3):08x}",
                       f"{packet.sca_frame(0xB4, 0x20):08x}", f"{packet.sca_frame(0x40):08x}"]


# ---------------------------------------------------------------- faults --
def _flat(nt=24 * 30, val=-2.0):
    rng = np.random.default_rng(0)
    t = val + np.cumsum(rng.normal(0, 0.02, (nt, 5)), axis=0)
    return np.round(t * 16) / 16


def test_disconnect_and_power_on_values_are_removed():
    t = _flat()
    t[100:110, 2] = sim.DISCONNECTED
    t[200, 1] = sim.POWER_ON
    valid, flags = faults.hourly_checks(t)
    assert not valid[100:110, 2].any() and not valid[200, 1]
    assert [(f.probe, f.kind) for f in flags] == [(2, "disconnect")]   # one 85 C reading is dropped, not flagged


def test_lost_packets_do_not_split_a_disconnect():
    t = _flat()
    t[100:200, 0] = sim.DISCONNECTED
    t[150:153] = np.nan
    _, flags = faults.hourly_checks(t)
    assert len([f for f in flags if f.kind == "disconnect"]) == 1


def test_stuck_probe_flagged_after_a_week():
    t = _flat(24 * 20)
    t[48:, 3] = t[48, 3]
    valid, flags = faults.hourly_checks(t)
    st = [f for f in flags if f.kind == "stuck"]
    assert len(st) == 1 and st[0].probe == 3 and st[0].hour == 48 + faults.STUCK_H - 1
    assert not valid[48:, 3].any()


def test_drift_caught_at_freeze_back(node):
    t = node.temps_clean.copy()
    start = 24 * 400                                  # early February of the second year
    t[start:, 1] += 2.5 * np.arange(len(t) - start) / 8760
    _, _, flags = faults.check(t, node.t0)
    d = [f for f in flags if f.kind == "drift" and f.probe == 1]
    assert d and start < d[0].hour < start + 24 * 330


def test_healthy_node_has_no_drift_flags(node):
    _, _, flags = faults.check(node.temps_clean, node.t0)
    assert not [f for f in flags if f.kind == "drift"]


# ------------------------------------------------------------------ thaw --
def test_naive_is_deepest_probe_above_zero():
    d = np.array([[3.0, 1.0, -0.1, -1, -2], [-1, -1, -1, -1, -1], [5, 4, 3, 2, 1]])
    assert list(thaw.naive(d)) == [0.5, 0.0, 2.0]


def test_estimate_uses_thawed_gradient_and_censors():
    d = np.array([[6.0, 4.0, -0.05, -1, -2],     # gradient 8 C/m: front at 1.0 m, capped by the frozen probe
                  [6.0, 4.0, 2.0, 0.0, -1],      # front between 1.0 and 1.5 m
                  [5, 4, 3, 2, 1]])              # all thawed: deeper than the string
    est, cens = thaw.estimate(d)
    assert 0.5 < est[0] <= 1.0 and 1.0 < est[1] <= 1.5
    assert cens.tolist() == [False, False, True] and est[2] > 2.0


def test_estimate_beats_naive_on_simulated_node(node):
    _, daily, _ = faults.check(node.temps_clean, node.t0)
    nd = node.days
    truth = node.true_thaw[:nd * 24].reshape(nd, 24).mean(1)
    est, cens = thaw.estimate(daily, node.air_daily[:nd])
    nv = thaw.naive(thaw.raw_daily(node.temps_clean))
    m = (truth > 0) & (truth < 2.0) & ~np.isnan(est)
    assert np.mean(np.abs(est - truth)[m]) < 0.06
    assert np.mean(np.abs(est - truth)[m]) < np.mean(np.abs(nv - truth)[m]) / 3


# -------------------------------------------------------------- forecast --
def test_stefan_fit_recovers_coefficient():
    tdd = np.linspace(10, 900, 50)
    e, n = forecast.stefan_fit(0.05 * np.sqrt(tdd), tdd)
    assert e == pytest.approx(0.05) and n > 5


def test_tdd_resets_each_year():
    doy = np.array([90, 91, 92, 365, 1, 91, 92])
    air = np.array([5, 5, 5, -1, 3, 2, 2.0])
    assert forecast.tdd(air, doy).tolist() == [0, 5, 10, 10, 0, 2, 4]


def test_forecast_only_uses_earlier_years():
    rng = np.random.default_rng(1)
    years = np.repeat(np.arange(2010, 2016), 365)
    doys = np.tile(np.arange(1, 366), 6)
    air = 15 * np.sin(2 * np.pi * (doys - 110) / 365) - 8 + rng.normal(0, 2, len(doys))
    rem_2013 = forecast.remaining_tdd(air, doys, years, 2013, 196)
    assert len(rem_2013) == 3
    air2 = air.copy()
    air2[years == 2015] += 50                          # a later year must not change the forecast
    assert np.allclose(forecast.remaining_tdd(air2, doys, years, 2013, 196), rem_2013)


# ------------------------------------------------------------------ tilt --
def test_temperature_coefficient_from_daily_cycle():
    rng = np.random.default_rng(2)
    nt = 24 * 200
    h = np.arange(nt)
    box = 20 * np.sin(2 * np.pi * h / 8760) + 5 * np.sin(2 * np.pi * h / 24)
    slow = np.cumsum(rng.normal(0, 0.0005, nt))[:, None] * [1, 0]   # ground creep mixed with the season
    t = 0.004 * box[:, None] * [1, -1] + slow + rng.normal(0, 0.005, (nt, 2))
    c = tilt.temp_coefficient(t, box)
    assert c[0] == pytest.approx(0.004, rel=0.05) and c[1] == pytest.approx(-0.004, rel=0.05)


def test_cusum_catches_small_movement_threshold_misses():
    rng = np.random.default_rng(3)
    nd = 400
    nt = 24 * nd
    h = np.arange(nt)
    box = -15 + 25 * np.sin(2 * np.pi * (h / 24 - 110) / 365) + 4 * np.cos(2 * np.pi * (h % 24 - 13) / 24)
    move = 0.2 * np.clip((h - 24 * 250) / (24 * 20), 0, 1)
    t = np.stack([0.004 * box + move, -0.003 * box], 1) + rng.normal(0, 0.005, (nt, 2))
    ev = [sim.Event("heave", 24 * 250, 24 * 20, 0.2, 0.0)]
    a = tilt.detect(t, box, k=1.0, h=15.0)
    det, delays, false = tilt.score(a, ev, nd)
    assert det == 1 and false == 0 and delays[0] < 15
    det_b, _, _ = tilt.score(tilt.threshold_baseline(t, 0.5), ev, nd)
    assert det_b == 0


# ---------------------------------------------------- ingest and the CLI --
def test_log_roundtrip_matches_node(node, tmp_path):
    lines = list(ingest.node_to_log(node, node_id=3))
    lines.insert(5, lines[4])                                         # duplicate packet
    lines.insert(9, json.dumps({"t": 0, "hex": "00" * 29}))           # corrupt packet
    s = ingest.read_log(lines)
    assert s.node == 3 and s.duplicates == 1 and s.bad_crc == 1
    m = ~np.isnan(node.temps[:, 0])
    assert np.array_equal(s.temps[:len(node.temps)][m], node.temps[m])
    assert np.allclose(s.tilt[:len(node.tilt)][m], node.tilt[m], atol=0.003)


def test_cli_decode(capsys):
    hexs = packet.Packet(2, 9, (16, 0, -16, -2032, 1360), (0, 0, 5400), 5662, 3300).encode().hex()
    assert cli(["decode", hexs]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["temps_c"] == [1.0, 0.0, -1.0, -127.0, 85.0] and out["node"] == 2


def test_gateway_line_parsing():
    rec = ingest.parse_gateway_line("PS,0a0b,-97.5,6.2\r\n", 1700000000.7)
    assert rec == {"t": 1700000000, "hex": "0a0b", "rssi": -97.5, "snr": 6.2}
    assert ingest.parse_gateway_line("READY", 0) is None
