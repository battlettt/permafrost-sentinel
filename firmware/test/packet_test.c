// Host test: prints a fixed packet and SCA3300 frames so pytest can compare them with the Python side.
#include <stdio.h>
#include "../sentinel/packet.h"

int main(void) {
  ps_reading_t r = {.node = 7, .seq = 65000, .temps_raw = {113, -3, -2032, 1360, PS_NO_PROBE},
                    .acc = {1234, -567, 5399}, .sca_temp_raw = 5662, .batt_mv = 3312, .batt_temp_c = -12, .flags = 5};
  uint8_t b[PS_PACKET_SIZE];
  ps_encode(&r, b);
  for (int i = 0; i < PS_PACKET_SIZE; i++) printf("%02x", b[i]);
  printf("\n%08x %08x %08x %08x\n", sca_frame(0x04, 0), sca_frame(0xB4, 3), sca_frame(0xB4, 0x20), sca_frame(0x40, 0));
  return 0;
}
