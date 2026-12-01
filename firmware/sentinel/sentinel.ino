// Permafrost Sentinel node firmware: ESP32-S3 PowerFeather V2.
// Wakes once an hour, powers the sensors, reads five DS18B20 probes and the SCA3300 inclinometer,
// sends one 29-byte LoRa packet, switches the sensors off and sleeps.
//
// Libraries (Arduino Library Manager): PowerFeather-SDK 2.x, OneWire, DallasTemperature, RadioLib 7.x (8.0 changed begin()).
// Board: ESP32-S3 PowerFeather, revision V2 (Espressif ESP32 core 2.0.15 or newer).

#include <PowerFeather.h>
#include <SPI.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <RadioLib.h>
#include "config.h"
#include "packet.h"

using namespace PowerFeather;

// Pins (PowerFeather V2 labels -> ESP32-S3 GPIO)
static const int PIN_SCK = 39, PIN_MOSI = 40, PIN_MISO = 41;   // SCK, MO, MI
static const int PIN_LORA_CS = 15;    // D5
static const int PIN_LORA_RST = 16;   // D6
static const int PIN_LORA_G0 = 17;    // D9
static const int PIN_LORA_G1 = 18;    // D10
static const int PIN_SCA_CS = 11;     // D13
static const int PIN_ONEWIRE = 10;    // A0, 4.7 kOhm pull-up to 3V3

RTC_DATA_ATTR uint16_t seq = 0;

OneWire ow(PIN_ONEWIRE);
DallasTemperature probes(&ow);
SPIClass spi(FSPI);
SX1276 radio = new Module(PIN_LORA_CS, PIN_LORA_G0, PIN_LORA_RST, PIN_LORA_G1, spi);

// ---------------------------------------------------------------- SCA3300 --
// SPI mode 0 (datasheet: 0.1 to 8 MHz), 32-bit frames. Off-frame protocol: each transfer returns the answer to the previous one.
static uint32_t sca_xfer(uint32_t frame) {
  spi.beginTransaction(SPISettings(500000, MSBFIRST, SPI_MODE0));   // 0.5 MHz: the sensor is on about 1.5 m of Cat5e
  digitalWrite(PIN_SCA_CS, LOW);
  uint32_t r = 0;
  for (int i = 3; i >= 0; i--) r = (r << 8) | spi.transfer((frame >> (8 * i)) & 0xFF);
  digitalWrite(PIN_SCA_CS, HIGH);
  spi.endTransaction();
  delayMicroseconds(10);   // datasheet: CSB high at least 10 us between frames
  return r;
}

static bool sca_ok(uint32_t r) {
  return sca_crc8(r >> 8) == (r & 0xFF) && ((r >> 24) & 0x03) == 0x01;
}

static int16_t sca_data(uint32_t r) { return (int16_t)((r >> 8) & 0xFFFF); }

// Start-up per datasheet Table 11: reset, mode 4 (1.5 g, 10 Hz), wait 100 ms, read STATUS three times.
static bool sca_start() {
  delay(3);
  sca_xfer(SCA_SW_RESET);
  delay(3);
  sca_xfer(SCA_MODE4);
  delay(100);
  sca_xfer(SCA_READ_STATUS);
  sca_xfer(SCA_READ_STATUS);
  uint32_t r = sca_xfer(SCA_READ_WHOAMI);       // returns STATUS (third read)
  r = sca_xfer(SCA_READ_WHOAMI);                // returns WHOAMI
  return sca_ok(r) && (sca_data(r) & 0xFF) == SCA_WHOAMI_VALUE;
}

// Mean of n readings of X, Y, Z; X and Y returned in quarter counts.
static bool sca_read(int16_t acc[3], uint16_t *temp_raw, int n = 64) {
  int32_t sx = 0, sy = 0, sz = 0;
  bool ok = true;
  sca_xfer(SCA_READ_ACC_X);
  for (int i = 0; i < n; i++) {
    uint32_t rx = sca_xfer(SCA_READ_ACC_Y);
    uint32_t ry = sca_xfer(SCA_READ_ACC_Z);
    uint32_t rz = sca_xfer(SCA_READ_ACC_X);
    ok &= sca_ok(rx) && sca_ok(ry) && sca_ok(rz);
    sx += sca_data(rx); sy += sca_data(ry); sz += sca_data(rz);
    delay(2);
  }
  sca_xfer(SCA_READ_TEMP);
  uint32_t rt = sca_xfer(SCA_READ_STATUS);
  ok &= sca_ok(rt);
  *temp_raw = (uint16_t)sca_data(rt);
  acc[0] = (int16_t)((4 * sx) / n);
  acc[1] = (int16_t)((4 * sy) / n);
  acc[2] = (int16_t)(sz / n);
  sca_xfer(SCA_POWER_DOWN);
  return ok;
}

// ----------------------------------------------------------------- probes --
static bool rom_set(const uint8_t *a) {
  for (int i = 0; i < 8; i++) if (a[i]) return true;
  return false;
}

static void print_roms() {
  DeviceAddress a;
  ow.reset_search();
  int n = 0;
  while (ow.search(a)) {
    Serial.printf("probe %d ROM: {", ++n);
    for (int i = 0; i < 8; i++) Serial.printf("0x%02X%s", a[i], i < 7 ? ", " : "}\n");
  }
  if (!n) Serial.println("no probes found: check the pull-up and the data wire");
}

// --------------------------------------------------------------------- main --
void setup() {
  uint32_t t_wake = millis();
  Serial.begin(115200);
  Board.init(BATTERY_MAH, Mainboard::BatteryType::Generic_LFP);
  Board.enableBatteryTempSense(true);
  Board.setSupplyMaintainVoltage(SOLAR_MPP_V);
  Board.setBatteryChargingMaxCurrent(CHARGE_MAX_MA);
  Board.enable3V3(true);              // sensors and radio hang off the switched 3V3 pin
  delay(20);

  ps_reading_t r = {};
  r.node = NODE_ID;
  r.seq = ++seq;

  probes.begin();
  probes.setResolution(12);
  probes.setWaitForConversion(false);
  probes.requestTemperatures();       // 750 ms; the inclinometer is read meanwhile
  uint32_t t_conv = millis();

  pinMode(PIN_SCA_CS, OUTPUT);
  digitalWrite(PIN_SCA_CS, HIGH);
  pinMode(PIN_LORA_CS, OUTPUT);
  digitalWrite(PIN_LORA_CS, HIGH);
  spi.begin(PIN_SCK, PIN_MISO, PIN_MOSI);
  bool sca = sca_start() && sca_read(r.acc, &r.sca_temp_raw);
  if (!sca) r.flags |= PS_FLAG_SCA_ERR;

  while (millis() - t_conv < 800) delay(5);
  bool configured = true;
  for (int i = 0; i < 5; i++) {
    if (!rom_set(PROBE_ROM[i])) { configured = false; r.temps_raw[i] = PS_NO_PROBE; continue; }
    float c = probes.getTempC(PROBE_ROM[i]);           // -127 if the probe did not answer
    r.temps_raw[i] = (int16_t)lroundf(c * 16.0f);
  }
  if (!configured) print_roms();

  float v = 0, bt = 0;
  if (Board.getBatteryVoltage(v) == Result::Ok) r.batt_mv = (uint16_t)lroundf(v * 1000.0f);
  r.batt_temp_c = 127;
  if (Board.getBatteryTemperature(bt) == Result::Ok) {
    r.batt_temp_c = (int8_t)lroundf(bt);
    // The charger already stops below 0 C (JEITA, via the 103AT thermistor). Belt and braces:
    bool cold = bt < 1.0f;
    Board.enableBatteryCharging(!cold);
    if (cold) r.flags |= PS_FLAG_COLD;
    else r.flags |= PS_FLAG_CHARGING;
  }

  uint8_t buf[PS_PACKET_SIZE];
  ps_encode(&r, buf);
  // Antenna must be connected before this runs.
  if (radio.begin(LORA_FREQ_MHZ, LORA_BW_KHZ, LORA_SF, LORA_CR, RADIOLIB_SX127X_SYNC_WORD, LORA_POWER_DBM, 8, 0) == RADIOLIB_ERR_NONE) {
    radio.transmit(buf, sizeof(buf));
    radio.sleep();
  }
  Serial.printf("seq %u sent, awake %lu ms\n", r.seq, (unsigned long)(millis() - t_wake));
  Serial.flush();

  Board.enable3V3(false);
  uint64_t awake_us = (uint64_t)(millis() - t_wake) * 1000ULL;
  esp_sleep_enable_timer_wakeup((uint64_t)WAKE_INTERVAL_S * 1000000ULL - awake_us);
  esp_deep_sleep_start();
}

void loop() {}
