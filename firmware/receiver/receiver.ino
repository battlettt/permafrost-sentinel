// Permafrost Sentinel test gateway: an ESP32-S3 dev board with an RFM95W that prints every packet it hears
// as one line over USB: PS,<hex>,<rssi dBm>,<snr dB>. `permafrost listen` stamps and logs them.
// Libraries: RadioLib 7.x (8.0 changed begin()). Same radio settings as the node (see sentinel/config.h).

#include <SPI.h>
#include <RadioLib.h>

// ESP32-S3-DevKitC-1 pins; any free GPIOs work if you change these.
static const int PIN_SCK = 12, PIN_MISO = 13, PIN_MOSI = 11;
static const int PIN_CS = 10, PIN_RST = 9, PIN_G0 = 8, PIN_G1 = 7;

SPIClass spi(FSPI);
SX1276 radio = new Module(PIN_CS, PIN_G0, PIN_RST, PIN_G1, spi);
volatile bool got = false;

void IRAM_ATTR on_rx() { got = true; }

void setup() {
  Serial.begin(115200);
  spi.begin(PIN_SCK, PIN_MISO, PIN_MOSI);
  // Antenna must be connected before this runs.
  int st = radio.begin(915.0, 125.0, 9, 5, RADIOLIB_SX127X_SYNC_WORD, 14, 8, 0);
  if (st != RADIOLIB_ERR_NONE) {
    Serial.printf("ERR,radio begin %d\n", st);
    while (true) delay(1000);
  }
  radio.setDio0Action(on_rx, RISING);
  radio.startReceive();
  Serial.println("READY");
}

void loop() {
  if (!got) return;
  got = false;
  uint8_t buf[64];
  size_t n = radio.getPacketLength();
  if (n > sizeof(buf)) n = sizeof(buf);
  int st = radio.readData(buf, n);
  if (st == RADIOLIB_ERR_NONE) {
    Serial.print("PS,");
    for (size_t i = 0; i < n; i++) Serial.printf("%02x", buf[i]);
    Serial.printf(",%.1f,%.1f\n", radio.getRSSI(), radio.getSNR());
  }
  radio.startReceive();
}
