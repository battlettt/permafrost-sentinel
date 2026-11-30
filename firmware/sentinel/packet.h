// Permafrost Sentinel packet and SCA3300 frame helpers. Plain C so the host test can compile it.
// Must match permafrost/packet.py byte for byte (tests/test_permafrost.py checks this).
#pragma once
#include <stdint.h>
#include <stddef.h>

#define PS_PACKET_VERSION 1
#define PS_PACKET_SIZE 29
#define PS_NO_PROBE (-32768)
#define PS_FLAG_SCA_ERR 0x01
#define PS_FLAG_CHARGING 0x02
#define PS_FLAG_COLD 0x04

typedef struct {
  uint16_t node;
  uint16_t seq;
  int16_t temps_raw[5];   // 1/16 C, shallowest first
  int16_t acc[3];         // X and Y in quarter counts, Z in counts (mode 4: 5400 counts per g)
  uint16_t sca_temp_raw;  // C = -273 + raw / 18.9
  uint16_t batt_mv;
  int8_t batt_temp_c;     // 127 = not measured
  uint8_t flags;
} ps_reading_t;

static inline uint16_t ps_crc16(const uint8_t *d, size_t n) {
  // CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < n; i++) {
    crc ^= (uint16_t)d[i] << 8;
    for (int b = 0; b < 8; b++) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
  }
  return crc;
}

static inline void ps_put16(uint8_t *p, uint16_t v) { p[0] = v & 0xFF; p[1] = v >> 8; }

static inline size_t ps_encode(const ps_reading_t *r, uint8_t out[PS_PACKET_SIZE]) {
  uint8_t *p = out;
  *p++ = PS_PACKET_VERSION;
  ps_put16(p, r->node); p += 2;
  ps_put16(p, r->seq); p += 2;
  for (int i = 0; i < 5; i++) { ps_put16(p, (uint16_t)r->temps_raw[i]); p += 2; }
  for (int i = 0; i < 3; i++) { ps_put16(p, (uint16_t)r->acc[i]); p += 2; }
  ps_put16(p, r->sca_temp_raw); p += 2;
  ps_put16(p, r->batt_mv); p += 2;
  *p++ = (uint8_t)r->batt_temp_c;
  *p++ = r->flags;
  ps_put16(p, ps_crc16(out, PS_PACKET_SIZE - 2));
  return PS_PACKET_SIZE;
}

// SCA3300 SPI frame CRC: CRC-8, poly 0x1D, init 0xFF, inverted, over the top 24 bits of the frame.
static inline uint8_t sca_crc8(uint32_t word24) {
  uint8_t crc = 0xFF;
  for (int i = 23; i >= 0; i--) {
    uint8_t bit = (word24 >> i) & 1;
    uint8_t top = (crc >> 7) & 1;
    crc <<= 1;
    if (bit ^ top) crc ^= 0x1D;
  }
  return (uint8_t)~crc;
}

static inline uint32_t sca_frame(uint8_t op_addr, uint16_t data) {
  uint32_t w = ((uint32_t)op_addr << 16) | data;
  return (w << 8) | sca_crc8(w);
}

// Datasheet Table 15 (SCA3300-D01 Rev. 3)
#define SCA_READ_ACC_X 0x040000F7UL
#define SCA_READ_ACC_Y 0x080000FDUL
#define SCA_READ_ACC_Z 0x0C0000FBUL
#define SCA_READ_TEMP 0x140000EFUL
#define SCA_READ_STATUS 0x180000E5UL
#define SCA_READ_WHOAMI 0x40000091UL
#define SCA_MODE4 0xB4000338UL
#define SCA_SW_RESET 0xB4002098UL
#define SCA_POWER_DOWN 0xB400046BUL
#define SCA_WHOAMI_VALUE 0x51
