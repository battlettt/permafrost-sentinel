"""The 29-byte LoRa packet a node sends once an hour, and SCA3300 helpers.

Layout, little-endian:
  0      u8   version (1)
  1-2    u16  node id
  3-4    u16  sequence number (wraps); gaps show lost packets
  5-14   5 x i16  probe temperatures, raw DS18B20 units (1/16 C), shallowest first.
                  -127 C (-2032) = probe did not answer, 85 C (1360) = power-on value, -32768 = no probe
  15-20  3 x i16  SCA3300 acceleration, mean of 64 samples: X and Y in quarter counts, Z in counts
                  (mode 4: 5400 counts per g; a quarter count is about 0.003 degrees of tilt)
  21-22  u16  SCA3300 temperature, raw (C = -273 + raw / 18.9)
  23-24  u16  battery voltage, mV
  25     i8   battery temperature, C (127 = not measured)
  26     u8   flags: bit0 SCA3300 status error, bit1 charging, bit2 too cold to charge
  27-28  u16  CRC-16/CCITT-FALSE of bytes 0-26
The gateway stamps each packet with its receive time; the node has no clock it could trust after a
winter of deep sleep.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass

FMT = "<BHH5h3hHHbB"
SIZE = struct.calcsize(FMT) + 2
VERSION = 1
NO_PROBE = -32768
LSB_PER_G_MODE4 = 5400
FLAG_SCA_ERR, FLAG_CHARGING, FLAG_COLD = 1, 2, 4


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final XOR."""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def sca_crc8(word24: int) -> int:
    """SCA3300 SPI frame CRC: CRC-8, poly 0x1D, init 0xFF, result inverted, over bits 31..8."""
    crc = 0xFF
    for i in range(23, -1, -1):
        bit = (word24 >> i) & 1
        top = (crc >> 7) & 1
        crc = (crc << 1) & 0xFF
        if bit ^ top:
            crc ^= 0x1D
    return (~crc) & 0xFF


def sca_frame(op_addr: int, data: int = 0) -> int:
    """32-bit SCA3300 command frame from its top byte (RW + address) and 16-bit data."""
    w = ((op_addr & 0xFF) << 16) | (data & 0xFFFF)
    return (w << 8) | sca_crc8(w)


def sca_temperature(raw: int) -> float:
    return -273.0 + raw / 18.9


def tilt_deg(ax: float, ay: float, az: float) -> tuple[float, float]:
    """Tilt about the two horizontal axes, sensor Z pointing up the post."""
    return (math.degrees(math.atan2(ax, math.hypot(ay, az))), math.degrees(math.atan2(ay, math.hypot(ax, az))))


def acc_from_tilt(tx: float, ty: float, lsb: int = LSB_PER_G_MODE4) -> tuple[int, int, int]:
    """Packet acceleration fields for a tilt (inverse of Packet.tilt, unit gravity; used by the simulator)."""
    a, b = math.tan(math.radians(tx)), math.tan(math.radians(ty))
    # tilt_deg: tan(tx) = x / hypot(y, z), tan(ty) = y / hypot(x, z); solve for unit vector
    z2 = 1.0 / (1 + (a * a * (1 + b * b) + b * b * (1 + a * a)) / (1 - a * a * b * b))
    x = a * math.sqrt((1 + b * b) * z2 / (1 - a * a * b * b))
    y = b * math.sqrt((1 + a * a) * z2 / (1 - a * a * b * b))
    return round(4 * x * lsb), round(4 * y * lsb), round(math.sqrt(z2) * lsb)


@dataclass
class Packet:
    node: int
    seq: int
    temps_raw: tuple          # 5 ints, 1/16 C
    acc: tuple                # 3 ints
    sca_temp_raw: int
    batt_mv: int
    batt_temp_c: int = 127
    flags: int = 0
    version: int = VERSION

    @property
    def temps_c(self):
        return [None if r == NO_PROBE else r / 16.0 for r in self.temps_raw]

    @property
    def tilt(self):
        return tilt_deg(self.acc[0] / 4, self.acc[1] / 4, self.acc[2])

    @property
    def box_c(self):
        return sca_temperature(self.sca_temp_raw)

    def encode(self) -> bytes:
        body = struct.pack(FMT, self.version, self.node, self.seq & 0xFFFF, *self.temps_raw, *self.acc,
                           self.sca_temp_raw, self.batt_mv, self.batt_temp_c, self.flags)
        return body + struct.pack("<H", crc16(body))


class PacketError(ValueError):
    pass


def decode(b: bytes) -> Packet:
    if len(b) != SIZE:
        raise PacketError(f"length {len(b)}, expected {SIZE}")
    body, (crc,) = b[:-2], struct.unpack("<H", b[-2:])
    if crc16(body) != crc:
        raise PacketError("CRC mismatch")
    v = struct.unpack(FMT, body)
    if v[0] != VERSION:
        raise PacketError(f"unknown version {v[0]}")
    return Packet(node=v[1], seq=v[2], temps_raw=tuple(v[3:8]), acc=tuple(v[8:11]), sca_temp_raw=v[11],
                  batt_mv=v[12], batt_temp_c=v[13], flags=v[14], version=v[0])


def temp_raw(c: float | None) -> int:
    if c is None or (isinstance(c, float) and math.isnan(c)):
        return NO_PROBE
    return int(round(c * 16))


def airtime_s(payload: int = SIZE, sf: int = 9, bw_hz: int = 125_000, cr: int = 1, preamble: int = 8,
              explicit_header: bool = True, crc: bool = True) -> float:
    """LoRa time on air from the Semtech SX1276 datasheet formula."""
    t_sym = (2 ** sf) / bw_hz
    de = 1 if t_sym > 0.016 else 0
    ih = 0 if explicit_header else 1
    n = 8 + max(math.ceil((8 * payload - 4 * sf + 28 + 16 * int(crc) - 20 * ih) / (4 * (sf - 2 * de))) * (cr + 4), 0)
    return (preamble + 4.25) * t_sym + n * t_sym
