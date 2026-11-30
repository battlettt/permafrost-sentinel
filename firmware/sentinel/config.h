// Per-node settings. Edit before flashing.
#pragma once

#define NODE_ID 1
#define WAKE_INTERVAL_S 3600

// ROM codes of the five probes, shallowest (0.25 m) first. Leave all zero, flash, and the node prints the
// codes it finds over USB serial; copy them here in depth order (see the build manual).
static const uint8_t PROBE_ROM[5][8] = {
  {0}, {0}, {0}, {0}, {0},
};

// Battery: one LiFePO4 cell. Capacity in mAh, as printed on the cell.
#define BATTERY_MAH 6000
#define CHARGE_MAX_MA 600          // 0.1 C: gentle, and well inside the cell's cold-weather rating
#define SOLAR_MPP_V 5.0f           // panel voltage the charger holds; about 0.8 x the panel's Vmp (6 V panel)

// LoRa: 902 to 928 MHz, licence-exempt in Canada at low power.
#define LORA_FREQ_MHZ 915.0f
#define LORA_BW_KHZ 125.0f
#define LORA_SF 9
#define LORA_CR 5
#define LORA_POWER_DBM 14
